"""Encrypted WebSocket connection to the Hatch daemon service."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Self
from urllib.parse import urlencode

from musectl.adapters.noise.crypto import (
    DecryptError,
    HandshakeError,
    Initiator,
    client_hello_payload,
)
from musectl.adapters.noise.mapping import Effect, FailureKind, Flow, Stage
from musectl.adapters.noise.secret import Secret
from musectl.adapters.noise.wire import (
    AppRequest,
    AppResponse,
    BodyChunk,
    Header,
    Reassembler,
    Reset,
    ServiceFrame,
    WireError,
    decode_response_envelope,
    encode_request_envelope,
    split_message,
)
from musectl.domain.problem import MuseProblem, NotSent, ProblemDetails

_PATH = "/v1/noise"


@dataclass(frozen=True)
class Endpoint:
    scheme: str = "wss"
    host: str = "hatch.metaaivm.com"
    path: str = _PATH


class UpgradeRefused(NotSent):
    """The service answered the WebSocket upgrade with an HTTP status, not a socket."""

    def __init__(self, problem: ProblemDetails, status: int) -> None:
        super().__init__(problem)
        self.status = status


def _receive_failure(error: Exception) -> FailureKind:
    """MALFORMED for a bad frame or an over-size close (1009), CLOSED otherwise."""
    rcvd = getattr(error, "rcvd", None)
    too_big = (
        getattr(rcvd, "code", None) == 1009
        or getattr(getattr(error, "sent", None), "code", None) == 1009
    )
    bad = isinstance(error, (DecryptError, WireError, ValueError, TypeError))
    return FailureKind.MALFORMED if bad or too_big else FailureKind.CLOSED


def _open_failure(error: Exception) -> FailureKind:
    """The failure kind of a connection that could not be opened."""
    status = getattr(getattr(error, "response", None), "status_code", None)
    if status in (401, 403):
        return FailureKind.AUTH_REJECTED
    if status == 429:
        return FailureKind.RATE_LIMITED
    if status is not None:
        return FailureKind.UNREACHABLE
    if isinstance(error, (HandshakeError, DecryptError, WireError, ValueError)):
        return FailureKind.MALFORMED
    if isinstance(error, TimeoutError):
        return FailureKind.TIMEOUT
    return FailureKind.UNREACHABLE


@dataclass
class _Stream:
    effect: Effect
    queue: asyncio.Queue[AppResponse | BodyChunk | MuseProblem] = field(
        default_factory=lambda: asyncio.Queue(maxsize=1024)
    )
    finished: bool = False


class StreamHandle:
    def __init__(self, conn: HatchConnection, stream_id: int, stream: _Stream) -> None:
        self.stream_id = stream_id
        self._conn = conn
        self._stream = stream

    async def next_event(self, timeout_s: float | None) -> AppResponse | BodyChunk:
        try:
            if timeout_s is None or not self._stream.queue.empty():
                # What has arrived is used, even when the limit has passed.
                item = await self._stream.queue.get()
            else:
                item = await asyncio.wait_for(self._stream.queue.get(), timeout_s)
        except TimeoutError as error:
            raise self._conn._problem(
                FailureKind.TIMEOUT, Stage.AWAITING_RESULT, self._stream.effect
            ) from error
        if isinstance(item, MuseProblem):
            raise item
        return item

    def discard(self) -> None:
        """Forget the stream: frames that still arrive for it are dropped."""
        self._conn._streams.pop(self.stream_id, None)


class HatchConnection:
    def __init__(
        self, ws, send_cipher, receive_cipher, flow: Flow, locale: str
    ) -> None:
        self._ws = ws
        self._send = send_cipher
        self._receive = receive_cipher
        self._flow = flow
        self._locale = locale
        self._streams: dict[int, _Stream] = {}
        self._next_stream = 1
        self._unknown_frames = 0
        self._receiver = asyncio.create_task(self._receive_loop())
        self._closed = False
        self._send_failed = False

    @classmethod
    async def open(
        cls,
        params: Mapping[str, Secret | str],
        *,
        flow: Flow,
        locale: str = "en-US",
        timeout_s: float = 15.0,
        endpoint: Endpoint = Endpoint(),
    ) -> HatchConnection:
        import websockets

        values = {
            key: value.reveal() if isinstance(value, Secret) else value
            for key, value in params.items()
        }
        values.update(app_id="hatch-web", request_id=str(uuid.uuid4()))
        url = f"{endpoint.scheme}://{endpoint.host}{endpoint.path}?{urlencode(values)}"
        logger = logging.getLogger("musectl.noise.websocket")
        if not any(
            isinstance(handler, logging.NullHandler) for handler in logger.handlers
        ):
            logger.addHandler(logging.NullHandler())
        logger.propagate = False
        logger.disabled = True
        ws = None
        established = False
        try:
            async with asyncio.timeout(timeout_s):
                ws = await websockets.connect(
                    url,
                    max_size=65_535,
                    open_timeout=timeout_s,
                    ping_interval=20,
                    ping_timeout=20,
                    compression=None,
                    logger=logger,
                )
                initiator = Initiator()
                await ws.send(
                    initiator.first_message(
                        client_hello_payload(secrets.token_bytes(32))
                    )
                )
                second = await ws.recv()
                if not isinstance(second, bytes):
                    raise WireError("handshake message is not binary")
                initiator.read_second(second)
                await ws.send(initiator.third_message())
                send_cipher, receive_cipher = initiator.finish()
            connection = cls(ws, send_cipher, receive_cipher, flow, locale)
            established = True
            return connection
        except KeyboardInterrupt:
            raise flow.problem(
                FailureKind.INTERRUPTED, Stage.BEFORE_DISPATCH, Effect.READ, _PATH
            ) from None
        except Exception as error:  # noqa: BLE001 - transport and handshake failures are mapped without their messages
            problem = flow.problem(
                _open_failure(error), Stage.BEFORE_DISPATCH, Effect.READ, _PATH
            )
            # A proxy's refusal is another class, so the number is always the service's.
            if isinstance(error, websockets.InvalidStatus) and isinstance(
                problem, NotSent
            ):
                status = error.response.status_code
                detail = f"{problem.problem.detail}: HTTP status {status}"
                raise UpgradeRefused(
                    replace(problem.problem, detail=detail), status
                ) from None
            raise problem from None
        finally:
            if ws is not None and not established:
                # close() waits up to 10 s for a silent peer, even when cancelled.
                ws.transport.abort()

    def _problem(
        self, kind: FailureKind, stage: Stage, effect: Effect, route: str = ""
    ) -> MuseProblem:
        return self._flow.problem(kind, stage, effect, route)

    @property
    def broken(self) -> bool:
        """True once the connection can no longer carry a request."""
        return self._closed or self._send_failed

    async def send(self, request: AppRequest, effect: Effect) -> StreamHandle:
        if self.broken:
            raise self._problem(
                FailureKind.CLOSED, Stage.AFTER_DISPATCH, effect, request.path
            )
        stream_id = self._next_stream
        self._next_stream += 1
        headers = list(request.headers)
        headers.extend(
            (
                Header("x-request-id", str(uuid.uuid4())),
                Header("x-app-id", "hatch-web"),
                Header("Accept-Language", self._locale),
            )
        )
        if request.body:
            headers.append(Header("Content-Type", "application/json"))
        request = AppRequest(
            request.verb, request.path, tuple(headers), request.body, True
        )
        stream = _Stream(effect)
        self._streams[stream_id] = stream
        try:
            message = encode_request_envelope(stream_id, request)
            chunks = split_message(message)
        except ValueError as error:
            self._streams.pop(stream_id)
            raise self._problem(
                FailureKind.INVALID, Stage.BEFORE_DISPATCH, effect, request.path
            ) from error
        try:
            for chunk in chunks:
                if effect in (Effect.SPEND, Effect.MUTATE):
                    self._flow.mark_dispatched(effect)
                await self._ws.send(self._send.encrypt(b"", chunk))
        except KeyboardInterrupt:
            raise self._problem(
                FailureKind.INTERRUPTED, Stage.AFTER_DISPATCH, effect, request.path
            ) from None
        except Exception as error:  # noqa: BLE001 - every send failure uses the command dispatch latch
            # A half-sent frame leaves the cipher state unknown, so the connection is unusable.
            self._send_failed = True
            if isinstance(error, TimeoutError):
                kind = FailureKind.TIMEOUT
            else:
                kind = FailureKind.CLOSED
            raise self._problem(
                kind, Stage.AFTER_DISPATCH, effect, request.path
            ) from None
        return StreamHandle(self, stream_id, stream)

    async def _receive_loop(self) -> None:
        kind = FailureKind.CLOSED
        stage = Stage.AWAITING_RESULT
        try:
            reassembler = Reassembler()
            async for encrypted in self._ws:
                message = reassembler.feed(self._receive.decrypt(b"", encrypted))
                if message is not None:
                    self._route_frame(decode_response_envelope(message))
        except KeyboardInterrupt:
            kind = FailureKind.INTERRUPTED
        except Exception as error:  # noqa: BLE001 - any receive failure ends all active streams
            kind = _receive_failure(error)
        finally:
            self._closed = True
            with contextlib.suppress(Exception):
                await self._ws.close()
            self._fail_open_streams(kind, stage)

    def _route_frame(self, frame: ServiceFrame) -> None:
        stream = self._streams.get(frame.stream_id)
        if stream is None or stream.finished:
            self._unknown_frames += 1
            return
        event = frame.event
        if isinstance(event, Reset):
            stream.finished = True
            self._enqueue(
                stream,
                self._problem(FailureKind.RESET, Stage.AWAITING_RESULT, stream.effect),
            )
            return
        if not isinstance(event, (AppResponse, BodyChunk)):
            raise WireError("unexpected request frame from service")
        self._enqueue(stream, event)
        if (isinstance(event, AppResponse) and event.end_body) or (
            isinstance(event, BodyChunk) and event.end
        ):
            stream.finished = True

    @staticmethod
    def _enqueue(stream: _Stream, item: AppResponse | BodyChunk | MuseProblem) -> None:
        if stream.queue.full():
            raise WireError("stream event queue is full")
        stream.queue.put_nowait(item)

    def _fail_open_streams(self, kind: FailureKind, stage: Stage) -> None:
        for stream in self._streams.values():
            if not stream.finished:
                if stream.queue.full():
                    stream.queue.get_nowait()
                stream.queue.put_nowait(self._flow.problem(kind, stage, stream.effect))
                stream.finished = True

    async def close(self) -> None:
        try:
            if not self._closed:
                try:
                    await self._ws.close()
                except KeyboardInterrupt:
                    raise self._problem(
                        FailureKind.INTERRUPTED, Stage.AWAITING_RESULT, Effect.READ
                    ) from None
                except Exception:  # noqa: BLE001 - close failures use the stable transport mapping
                    raise self._problem(
                        FailureKind.CLOSED, Stage.AWAITING_RESULT, Effect.READ
                    ) from None
                self._closed = True
        finally:
            if not self._receiver.done():
                self._receiver.cancel()
            await asyncio.gather(self._receiver, return_exceptions=True)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        # A close failure must neither replace the block's outcome nor fail a successful block.
        with contextlib.suppress(MuseProblem):
            await self.close()
