"""HTTP-like RPC routes carried over a HatchConnection."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from urllib.parse import urlencode

from musectl.adapters.noise.connection import HatchConnection
from musectl.adapters.noise.mapping import Effect, FailureKind, Flow, Stage
from musectl.adapters.noise.wire import AppRequest, AppResponse, Header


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
    "history": Route("GET", "/chat/history", Effect.READ),
    "history_window": Route("GET", "/chat/history-window", Effect.READ),
    "subscribe": Route("POST", "/chat/subscribe", Effect.READ, stream=True),
    "stream": Route("POST", "/chat/stream", Effect.SPEND, stream=True),
    "fs_library": Route("POST", "/fs/library", Effect.READ),
    "fs_list": Route("POST", "/fs/list", Effect.READ),
    "fs_stat": Route("POST", "/fs/stat", Effect.READ),
    "fs_raw": Route("GET", "/fs/raw", Effect.READ, binary=True),
    "fs_export": Route("POST", "/fs/export", Effect.READ, binary=True),
    "idea_media": Route("GET", "/api/idea-cards/media", Effect.READ, binary=True),
    "fs_write": Route("POST", "/fs/write", Effect.MUTATE),
    "fs_mkdir": Route("POST", "/fs/mkdir", Effect.MUTATE),
    "fs_rename": Route("POST", "/fs/rename", Effect.MUTATE),
    "fs_delete": Route("POST", "/fs/delete", Effect.MUTATE),
}


@dataclass(frozen=True)
class RpcResult:
    status: int
    headers: tuple[Header, ...]
    body: bytes

    def json(self) -> object:
        try:
            return json.loads(self.body)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            from musectl.domain.problem import protocol_changed

            raise protocol_changed("Muse returned invalid JSON") from error

    def ok(self, flow: Flow, route: Route) -> RpcResult:
        if not 200 <= self.status < 300:
            raise flow.status_problem(self.status, route.effect, route.path)
        return self


async def call(
    conn: HatchConnection,
    route: Route,
    params: Mapping[str, object] | None = None,
    *,
    suffix: str = "",
    headers: tuple[Header, ...] = (),
    timeout_s: float = 60.0,
    max_bytes: int = 16 * 1024 * 1024,
) -> RpcResult:
    if max_bytes < 0:
        raise conn._flow.problem(
            FailureKind.INVALID, Stage.BEFORE_DISPATCH, route.effect, route.path
        )
    supplied_params = params is not None
    params = params or {}
    path = route.path + suffix
    body = b""
    if route.verb == "GET":
        if params:
            path += "?" + urlencode(params, doseq=True)
    elif supplied_params:
        try:
            body = json.dumps(params, separators=(",", ":"), ensure_ascii=False).encode(
                "utf-8"
            )
        except (TypeError, ValueError) as error:
            raise conn._flow.problem(
                FailureKind.INVALID, Stage.BEFORE_DISPATCH, route.effect, route.path
            ) from error
    handle = await conn.send(AppRequest(route.verb, path, headers, body), route.effect)
    status: int | None = None
    response_headers: tuple[Header, ...] = ()
    chunks: list[bytes] = []
    total = 0
    while True:
        event = await handle.next_event(timeout_s)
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
            return RpcResult(status or 0, response_headers, b"".join(chunks))


async def follow(
    conn: HatchConnection,
    route: Route,
    params: Mapping[str, object] | None = None,
    *,
    idle_timeout_s: float | None = None,
) -> AsyncIterator[dict[str, object]]:
    try:
        body = (
            json.dumps(params, separators=(",", ":"), ensure_ascii=False).encode()
            if params is not None
            else b""
        )
    except (TypeError, ValueError) as error:
        raise conn._flow.problem(
            FailureKind.INVALID, Stage.BEFORE_DISPATCH, route.effect, route.path
        ) from error
    handle = await conn.send(AppRequest(route.verb, route.path, (), body), route.effect)
    buffer = bytearray()
    while True:
        event = await handle.next_event(idle_timeout_s)
        if isinstance(event, AppResponse) and not 200 <= event.status < 300:
            raise conn._flow.status_problem(event.status, route.effect, route.path)
        data = event.body if isinstance(event, AppResponse) else event.data
        ended = event.end_body if isinstance(event, AppResponse) else event.end
        if len(buffer) + len(data) > 16 * 1024 * 1024:
            raise conn._flow.problem(
                FailureKind.MALFORMED, Stage.AWAITING_RESULT, route.effect, route.path
            )
        buffer.extend(data)
        while b"\n" in buffer:
            line, _, rest = buffer.partition(b"\n")
            buffer = bytearray(rest)
            if line:
                yield _json_line(bytes(line), conn, route)
        if ended:
            if buffer:
                yield _json_line(bytes(buffer), conn, route)
            return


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
