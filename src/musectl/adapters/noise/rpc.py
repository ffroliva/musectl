"""HTTP-like RPC routes carried over a HatchConnection."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from urllib.parse import urlencode

from musectl.adapters.noise import wire_trace
from musectl.adapters.noise.connection import HatchConnection, StreamHandle
from musectl.adapters.noise.mapping import Effect, FailureKind, Flow, Stage
from musectl.adapters.noise.wire import AppRequest, AppResponse, BodyChunk, Header

# The largest reply body musectl reads.
REPLY_MAX = 16 * 1024 * 1024


@dataclass(frozen=True)
class Route:
    verb: str
    path: str
    effect: Effect
    stream: bool = False
    binary: bool = False


ROUTES: Mapping[str, Route] = {
    "ping": Route("POST", "/api/ping", Effect.READ),
    "model": Route("GET", "/model", Effect.READ),
    "sessions": Route("GET", "/api/session/list", Effect.READ),
    "feed": Route("GET", "/api/feed", Effect.READ),
    "voices": Route("GET", "/api/voice/available-voices", Effect.READ),
    "spaces": Route("GET", "/spaces/v2", Effect.READ),
    "history": Route("GET", "/chat/history", Effect.READ),
    "chat_search": Route("GET", "/chat/search", Effect.READ),
    "history_window": Route("GET", "/chat/history-window", Effect.READ),
    "subscribe": Route("POST", "/chat/subscribe", Effect.READ, stream=True),
    "stream": Route("POST", "/chat/stream", Effect.SPEND, stream=True),
    "fs_library": Route("POST", "/fs/library", Effect.READ),
    "fs_list": Route("POST", "/fs/list", Effect.READ),
    "fs_stat": Route("POST", "/fs/stat", Effect.READ),
    "fs_raw": Route("GET", "/fs/raw", Effect.READ, binary=True),
    "fs_export": Route("POST", "/fs/export", Effect.READ, binary=True),
    "idea_media": Route("GET", "/api/idea-cards/media", Effect.READ, binary=True),
    "approvals": Route("GET", "/approvals", Effect.READ),
    "goals": Route("GET", "/goals", Effect.READ),
    "tasks": Route("GET", "/tasks", Effect.READ),
    "task_runs": Route("GET", "/tasks/runs", Effect.READ),
    "connectors": Route("GET", "/connectors", Effect.READ),
    "task_change": Route("POST", "/api/tasks", Effect.MUTATE),
    "session_delete": Route("POST", "/session/delete", Effect.MUTATE),
    "fs_write": Route("POST", "/fs/write", Effect.MUTATE),
    "fs_mkdir": Route("POST", "/fs/mkdir", Effect.MUTATE),
    "fs_rename": Route("POST", "/fs/rename", Effect.MUTATE),
    "fs_delete": Route("POST", "/fs/delete", Effect.MUTATE),
}

_MIN_RATE = 32 * 1024  # bytes per second


@dataclass(frozen=True)
class RpcResult:
    status: int
    headers: tuple[Header, ...]
    body: bytes

    def json(self) -> object:
        try:
            return json.loads(self.body)
        except ValueError as error:
            from musectl.domain.problem import protocol_changed

            raise protocol_changed("Muse returned invalid JSON") from error

    def ok(self, flow: Flow, route: Route) -> RpcResult:
        if not 200 <= self.status < 300:
            refused = flow.status_problem(self.status, route.effect, route.path)
            refused.http_status = self.status
            raise refused
        return self


async def call(
    conn: HatchConnection,
    route: Route,
    params: Mapping[str, object] | None = None,
    *,
    suffix: str = "",
    headers: tuple[Header, ...] = (),
    timeout_s: float = 60.0,
    max_bytes: int = REPLY_MAX,
) -> RpcResult:
    if max_bytes < 0:
        raise conn._flow.problem(
            FailureKind.INVALID, Stage.BEFORE_DISPATCH, route.effect, route.path
        )
    path = route.path + suffix
    body = b""
    if route.verb != "GET":
        body = _json_body(conn, route, params)
    elif params:
        path += "?" + urlencode(params, doseq=True)
    wire_trace.request(route.verb, route.path, params)
    handle = await conn.send(AppRequest(route.verb, path, headers, body), route.effect)
    try:
        return await _collect(handle, conn, route, timeout_s, max_bytes)
    finally:
        # Late frames of an abandoned reply must not fill the connection's queues.
        handle.discard()


async def _collect(
    handle: StreamHandle,
    conn: HatchConnection,
    route: Route,
    timeout_s: float,
    max_bytes: int,
) -> RpcResult:
    status: int | None = None
    response_headers: tuple[Header, ...] = ()
    chunks: list[bytes] = []
    total = 0
    clock = asyncio.get_running_loop().time
    deadline = clock() + timeout_s
    while True:
        # A large file may take long, so a binary route limits only the wait per event.
        # Any other answer earns time as it arrives: a slow link passes, a trickle ends.
        left = timeout_s if route.binary else deadline + total / _MIN_RATE - clock()
        event = await handle.next_event(left)
        if isinstance(event, AppResponse):
            status, response_headers = event.status, event.headers
            chunks.append(event.body)
            total += len(event.body)
            ended = event.end_body
        else:
            chunks.append(event.data)
            total += len(event.data)
            ended = event.end
        if total > max_bytes:
            raise conn._flow.problem(
                FailureKind.MALFORMED, Stage.AWAITING_RESULT, route.effect, route.path
            )
        if ended:
            joined = b"".join(chunks)
            wire_trace.response(route.path, status or 0, joined, binary=route.binary)
            return RpcResult(status or 0, response_headers, joined)


async def follow(
    conn: HatchConnection,
    route: Route,
    params: Mapping[str, object] | None = None,
    *,
    idle_timeout_s: float | None = None,
) -> AsyncGenerator[dict[str, object]]:
    body = _json_body(conn, route, params)
    wire_trace.request(route.verb, route.path, params)
    handle = await conn.send(AppRequest(route.verb, route.path, (), body), route.effect)
    try:
        buffer = bytearray()
        while True:
            event = await handle.next_event(idle_timeout_s)
            data, ended = _stream_part(event, conn, route)
            if len(buffer) + len(data) > REPLY_MAX:
                raise conn._flow.problem(
                    FailureKind.MALFORMED,
                    Stage.AWAITING_RESULT,
                    route.effect,
                    route.path,
                )
            buffer.extend(data)
            while b"\n" in buffer:
                line, _, rest = buffer.partition(b"\n")
                buffer = bytearray(rest)
                if line:
                    wire_trace.response(route.path, "stream", bytes(line))
                    yield _json_line(bytes(line), conn, route)
            if ended:
                if buffer:
                    wire_trace.response(route.path, "stream", bytes(buffer))
                    yield _json_line(bytes(buffer), conn, route)
                return
    finally:
        handle.discard()  # late frames must not fill the queues


def _json_body(
    conn: HatchConnection, route: Route, params: Mapping[str, object] | None
) -> bytes:
    """The JSON request body; empty when no parameters were supplied."""
    if params is None:
        return b""
    try:
        return json.dumps(params, separators=(",", ":"), ensure_ascii=False).encode()
    except (TypeError, ValueError) as error:
        raise conn._flow.problem(
            FailureKind.INVALID, Stage.BEFORE_DISPATCH, route.effect, route.path
        ) from error


def _stream_part(
    event: AppResponse | BodyChunk, conn: HatchConnection, route: Route
) -> tuple[bytes, bool]:
    """The bytes of a followed stream's event and whether it ends the stream."""
    if isinstance(event, BodyChunk):
        return event.data, event.end
    if not 200 <= event.status < 300:
        raise conn._flow.status_problem(event.status, route.effect, route.path)
    return event.body, event.end_body


def _json_line(line: bytes, conn: HatchConnection, route: Route) -> dict[str, object]:
    try:
        value = json.loads(line)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise conn._flow.problem(
            FailureKind.MALFORMED, Stage.AWAITING_RESULT, route.effect, route.path
        ) from error
    if not isinstance(value, dict):
        raise conn._flow.problem(
            FailureKind.MALFORMED, Stage.AWAITING_RESULT, route.effect, route.path
        )
    return value
