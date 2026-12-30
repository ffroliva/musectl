from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import websockets
from websockets.datastructures import Headers
from websockets.http11 import Response

from musectl.adapters.noise.connection import Endpoint
from musectl.adapters.noise.wire import (
    AppRequest,
    AppResponse,
    BodyChunk,
    Reassembler,
    Reset,
    ServiceFrame,
    decode_request_envelope,
    encode_response_envelope,
    split_message,
)
from tests.noise.noise_responder import Responder

Handler = Callable[
    [AppRequest], tuple[int, bytes] | tuple[int, tuple, bytes] | list[bytes]
]


def ndjson(lines: list[dict[str, object]], *, end: bool = True) -> list[bytes]:
    encoded = [json.dumps(line, separators=(",", ":")).encode() for line in lines]
    if end and encoded:
        encoded[-1] += b"\n"
    return encoded


class FakeHatch:
    def __init__(
        self,
        routes: dict[tuple[str, str], Handler] | None = None,
        *,
        canary: str = "CANARY-TOKEN",
    ) -> None:
        self._initial_routes = dict(routes or {})
        self.routes = dict(self._initial_routes)
        self.canary = canary
        self.received: list[AppRequest] = []
        self.query: dict[str, str] = {}
        self.upgrade_status: int | None = None
        self.reset_on: str | None = None
        self.close_after_request: str | None = None
        self.corrupt_next = False
        self.oversize_next = False
        self.delay_s = 0.0
        self.gap_s = 0.0  # before each event of a reply
        self.malformed_handshake = False
        self.unsolicited_stream_id: int | None = None
        self.reverse_responses = False
        self._deferred = None
        self._latest_ws = None
        self.server = None
        self._endpoint: Endpoint | None = None

    @property
    def endpoint(self) -> Endpoint:
        if self._endpoint is None:
            raise RuntimeError("fake server has not started")
        return self._endpoint

    async def start(self) -> None:
        async def process_request(connection, request):
            self.query = {
                k: v[-1] for k, v in parse_qs(urlsplit(request.path).query).items()
            }
            if self.upgrade_status is not None:
                return Response(
                    self.upgrade_status,
                    "Rejected",
                    Headers([("Content-Length", "0")]),
                    b"",
                )
            return None

        self.server = await websockets.serve(
            self._handle,
            "127.0.0.1",
            0,
            process_request=process_request,
            compression=None,
        )
        port = next(iter(self.server.sockets)).getsockname()[1]
        self._endpoint = Endpoint("ws", f"127.0.0.1:{port}", "/v1/noise")

    @property
    def url(self) -> str:
        return f"{self.endpoint.scheme}://{self.endpoint.host}{self.endpoint.path}"

    async def _handle(self, ws) -> None:
        self._latest_ws = ws
        responder = Responder()
        first = await ws.recv()
        if not isinstance(first, bytes):
            return
        hello = responder.read_first(first)
        if self.malformed_handshake:
            await ws.send("not binary")
            return
        await ws.send(responder.second_message(hello))
        third = await ws.recv()
        responder.read_third(third)
        send, receive = responder.finish()
        assembler = Reassembler()
        while True:
            try:
                data = receive.decrypt(b"", await ws.recv())
            except websockets.ConnectionClosed:
                return
            message = assembler.feed(data)
            if message is None:
                continue
            service, frame = decode_request_envelope(message)
            request = frame.event
            assert isinstance(request, AppRequest)
            listing = (request.verb, request.path) == ("GET", "/approvals")
            assert service == (1 if listing else 0)
            # An earlier test's request can arrive after reset().
            if ws is self._latest_ws:
                self.received.append(request)
            if self.delay_s:
                await asyncio.sleep(self.delay_s)
            if self.close_after_request == request.path:
                await ws.close()
                return
            if self.reset_on == request.path:
                frames = [Reset(1, "reset")]
            else:
                result = self.routes.get(
                    (request.verb, request.path), lambda _: (200, b"{}")
                )(request)
                if isinstance(result, list):
                    frames = [
                        BodyChunk(part, index == len(result) - 1)
                        for index, part in enumerate(result)
                    ]
                else:
                    if len(result) == 3:
                        status, headers, body = result
                    else:
                        status, body = result
                        headers = ()
                    frames = [AppResponse(status, headers, body, True)]
            if self.unsolicited_stream_id is not None:
                extra = encode_response_envelope(
                    ServiceFrame(
                        self.unsolicited_stream_id,
                        AppResponse(200, (), b"{}", True),
                    )
                )
                for chunk in split_message(extra):
                    await ws.send(send.encrypt(b"", chunk))
                self.unsolicited_stream_id = None
            if self.reverse_responses:
                if self._deferred is None:
                    self._deferred = (frame.stream_id, frames)
                    continue
                deferred_id, deferred_frames = self._deferred
                self._deferred = None
                self.reverse_responses = False
                if not await self._send_frames(ws, send, frame.stream_id, frames):
                    return
                if not await self._send_frames(ws, send, deferred_id, deferred_frames):
                    return
            elif not await self._send_frames(ws, send, frame.stream_id, frames):
                return

    async def _send_frames(self, ws, cipher, stream_id: int, frames) -> bool:
        if ws is self._latest_ws and self.oversize_next:
            self.oversize_next = False
            try:
                await ws.send(b"x" * 65_536)
            except websockets.ConnectionClosed:
                return False
            return False
        for event in frames:
            if self.gap_s:
                await asyncio.sleep(self.gap_s)
            payload = encode_response_envelope(ServiceFrame(stream_id, event))
            for chunk in split_message(payload):
                encrypted = cipher.encrypt(b"", chunk)
                if ws is self._latest_ws and self.corrupt_next:
                    self.corrupt_next = False
                    encrypted = encrypted[:-1] + bytes([encrypted[-1] ^ 1])
                try:
                    await ws.send(encrypted)
                except websockets.ConnectionClosed:
                    return False
        return True

    def reset(self) -> None:
        self._latest_ws = None
        self.routes.clear()
        self.routes.update(self._initial_routes)
        self.received.clear()
        self.query.clear()
        self.upgrade_status = None
        self.reset_on = self.close_after_request = None
        self.corrupt_next = self.oversize_next = False
        self.delay_s = self.gap_s = 0.0
        self.malformed_handshake = False
        self.unsolicited_stream_id = None
        self.reverse_responses = False
        self._deferred = None

    def unsolicited(self, stream_id: int) -> None:
        self.unsolicited_stream_id = stream_id

    async def close(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()
