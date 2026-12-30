"""Application ports backed by the Hatch WebSocket service."""

from __future__ import annotations

import asyncio
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import replace
from typing import cast

from musectl.adapters.noise.bootstrap import HatchBootstrap, UrllibBootstrap, bootstrap
from musectl.adapters.noise.connection import (
    Endpoint,
    HatchConnection,
    UpgradeRefused,
)
from musectl.adapters.noise.conversation_json import (
    SessionRow,
    history_query,
    parse_delete_reply,
    parse_history,
    parse_search,
    parse_sessions,
    primary_session,
)
from musectl.adapters.noise.feed_json import parse_feed
from musectl.adapters.noise.library_json import (
    library_request,
    parse_library,
    parse_listing,
    parse_spaces,
    parse_stat,
)
from musectl.adapters.noise.mapping import Effect, Flow
from musectl.adapters.noise.pacer import Pacer
from musectl.adapters.noise.rpc import REPLY_MAX, ROUTES, Route, RpcResult, call
from musectl.adapters.noise.voice_json import parse_voices
from musectl.adapters.noise.wire import Header
from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    ConversationSummary,
    DeleteReply,
    Transcript,
)
from musectl.domain.library import (
    EntryKind,
    LibraryPage,
    LibraryView,
    MediaRef,
    SignedUrl,
    WorkspaceEntry,
    WorkspaceFile,
    WorkspacePath,
)
from musectl.domain.problem import (
    PROBLEM_BASE,
    MuseProblem,
    NotSent,
    RequestFailed,
    capture_failed,
    invalid_input,
    network,
    protocol_changed,
    rate_limited,
    unexpected,
)
from musectl.domain.search import SearchHit, SearchQuery
from musectl.domain.terminal import terminal_safe
from musectl.domain.transport import FALLBACK_SLUGS

_HATCH = Endpoint()
_SPACES_QUERY = "?include_constructing=true"
_TOO_MANY = 429
_UNAVAILABLE = 503
# 502 was observed twice, on the first connection after a pause (KNOWN_ISSUES.md).
_MAYBE_ASLEEP = (502, 503, 504)
_UPGRADE_DELAYS_S = (2.0, 3.0)  # one more attempt after each
_UPGRADE_LIMIT_S = 20.0  # no attempt starts later than this after the first
BootstrapFactory = Callable[[str], Awaitable[HatchBootstrap]]
ConnectionFactory = Callable[..., Awaitable[HatchConnection]]


async def _default_bootstrap(cookies: str) -> HatchBootstrap:
    return await bootstrap(UrllibBootstrap(cookies))


async def _call(
    connection: HatchConnection,
    name: str,
    params: Mapping[str, object] | None,
    max_bytes: int,
    suffix: str = "",
) -> RpcResult:
    result = await call(
        connection,
        ROUTES[name],
        params,
        suffix=suffix,
        headers=(Header("Accept-Encoding", "identity"),),
        max_bytes=max_bytes,
    )
    if any(
        header.key.lower() == "content-encoding" and header.value.lower() != "identity"
        for header in result.headers
    ):
        raise protocol_changed("Muse returned an encoded response")
    return result


@contextmanager
def _one_request(connection: HatchConnection) -> Iterator[None]:
    """A failure while ``connection`` still works concerns this request alone."""
    try:
        yield
    except MuseProblem as error:
        if connection.broken or isinstance(error, RequestFailed):
            raise
        raise RequestFailed(error.problem, error.http_status) from error


class NoiseGateway:
    """One bootstrap and WebSocket connection per request, or one for a whole ``session()``.

    Every request waits its turn on the ``pacer``.
    """

    def __init__(
        self,
        cookie_header: str | Callable[[], str],
        bootstrap_factory: BootstrapFactory = _default_bootstrap,
        open_connection: ConnectionFactory = HatchConnection.open,
        endpoint: Endpoint = _HATCH,
        *,
        pacer: Pacer,
    ) -> None:
        self._endpoint = endpoint
        self._cookies = cookie_header
        self._bootstrap_factory = bootstrap_factory
        self._open_connection = open_connection
        self._account_key: str | None = None
        self._pacer = pacer
        self._session: ContextVar[HatchConnection | None] = ContextVar(
            "noise_session", default=None
        )

    async def _bootstrap(self) -> HatchBootstrap:
        cookies = self._cookies() if callable(self._cookies) else self._cookies
        return await self._bootstrap_factory(cookies)

    async def _dial(self, boot: HatchBootstrap) -> HatchConnection:
        # The page's gatewayUrl names a per-VM host that public DNS does not resolve;
        # the browser connects to the fixed Hatch endpoint and names the VM in vm_id.
        return await self._open_connection(
            boot.socket_params(),
            flow=Flow(),
            locale=boot.locale,
            endpoint=self._endpoint,
        )

    async def _upgrade(self, boot: HatchBootstrap) -> HatchConnection:
        """Connect; if the VM may be asleep, wake it again before each further attempt.

        Nothing is dispatched before the upgrade succeeds. The caller holds the pacer's
        turn, so the waits happen inside it.
        """
        deadline = asyncio.get_running_loop().time() + _UPGRADE_LIMIT_S
        try:
            return await self._dial(boot)
        except UpgradeRefused as error:
            if error.status not in _MAYBE_ASLEEP:
                raise
            refused = error
        attempts = 1
        try:
            for delay in _UPGRADE_DELAYS_S:
                async with asyncio.timeout_at(deadline):
                    boot = await self._bootstrap()  # wakes the VM, renews the admission
                    self._account_key = boot.account_key
                    await self._pacer.pause(delay)
                attempts += 1
                try:
                    return await self._dial(boot)
                except UpgradeRefused as error:
                    if error.status not in _MAYBE_ASLEEP:
                        raise
                    refused = error
        except TimeoutError:
            pass  # the limit passed: report the refusal below
        except MuseProblem as error:
            detail = (
                f"{error.problem.detail}; an earlier attempt was refused with "
                f"HTTP status {refused.status}"
            )
            error.problem = replace(error.problem, detail=detail)
            raise
        raise network.not_sent(
            f"{refused.problem.detail} (attempts: {attempts}); the Muse computer may "
            "still be waking"
        )

    async def _open(self) -> HatchConnection:
        try:
            boot = await self._bootstrap()
            self._account_key = boot.account_key
            return await self._upgrade(boot)
        except MuseProblem as error:
            if error.problem.type == PROBLEM_BASE + rate_limited.slug:
                self._pacer.back_off(self._pacer.backoff_s[0])
            raise

    async def connect(self) -> HatchConnection:
        """A connection of its own, for the one request that is not a read."""
        await self._pacer.wait_turn()
        try:
            return await self._open()
        finally:
            self._pacer.mark_done()

    async def _request(
        self,
        name: str,
        params: Mapping[str, object] | None = None,
        *,
        suffix: str = "",
    ):
        with self._fallback_allowed():
            result = await self._with_retries(name, params, REPLY_MAX, suffix=suffix)
            try:
                return result.json()
            except MuseProblem as error:  # an unreadable reply fails that request alone
                raise RequestFailed(error.problem) from error

    async def _request_bytes(
        self,
        name: str,
        params: Mapping[str, object] | None,
        max_bytes: int,
        *,
        suffix: str = "",
    ) -> bytes:
        with self._fallback_allowed():
            return (
                await self._with_retries(name, params, max_bytes, suffix=suffix)
            ).body

    @contextmanager
    def _fallback_allowed(self) -> Iterator[None]:
        """Outside a session, a transport failure is ``NotSent``: the browser may take over."""
        try:
            yield
        except MuseProblem as error:
            slug = error.problem.type.rsplit("#", 1)[-1]
            if (
                self._session.get() is None
                and slug in FALLBACK_SLUGS
                and not isinstance(error, NotSent)
            ):
                raise NotSent(error.problem, error.http_status) from error
            raise

    def _retry_read(self, route: Route, status: int, delays: Iterator[float]) -> bool:
        """Back off after a 429 or 503. Only a read with a 503 can be repeated."""
        if route.effect == Effect.READ and status == _UNAVAILABLE:
            delay = next(delays, None)
            if delay is None:
                return False
            self._pacer.back_off(delay)
            return True
        if status in (_TOO_MANY, _UNAVAILABLE):
            self._pacer.back_off(self._pacer.backoff_s[0])
            if route.effect == Effect.READ:
                raise rate_limited(f"Muse limited the requests at {route.path}")
        return False

    async def _with_retries(
        self,
        name: str,
        params: Mapping[str, object] | None,
        max_bytes: int,
        *,
        suffix: str = "",
        any_status: bool = False,
    ) -> RpcResult:
        """Send, retrying a read answered with 503; every attempt uses one connection.

        A failure of the request alone, on a connection that still works, is
        ``RequestFailed``; a 429, or a 503 that outlasts the retries, is not. With
        ``any_status`` the answer to a change is returned whatever its status.
        """
        route = ROUTES[name]
        connection = self._session.get()
        if connection is not None and route.effect != Effect.READ:
            raise unexpected.not_sent(f"a read-only session cannot send {route.path}")
        retriable = route.effect == Effect.READ
        delays = iter(self._pacer.backoff_s)
        async with AsyncExitStack() as owned:
            while True:
                await self._pacer.wait_turn()
                try:
                    if connection is None:
                        connection = await owned.enter_async_context(await self._open())
                    with _one_request(connection):
                        result = await _call(
                            connection, name, params, max_bytes, suffix
                        )
                finally:
                    self._pacer.mark_done()
                if not self._retry_read(route, result.status, delays):
                    break
        if retriable and result.status == _UNAVAILABLE:
            # An outage outlasted the retries: not one request's failure.
            return result.ok(connection._flow, route)
        if any_status:
            return result
        with _one_request(connection):
            return result.ok(connection._flow, route)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[NoiseGateway]:
        """One bootstrap and connection for the reads made inside; nothing else is sent.

        The connection belongs to the calling task (and the tasks it starts inside), so
        other tasks sharing this gateway keep their own.
        """
        existing = self._session.get()
        if existing is not None:
            yield self
            return
        await self._pacer.wait_turn()
        try:
            connection = await self._open()
        finally:
            self._pacer.mark_done()
        async with connection:
            token = self._session.set(connection)
            try:
                yield self
            finally:
                self._session.reset(token)

    async def check_session(self) -> bool:
        try:
            await self._request("ping")
        except MuseProblem as error:
            if error.problem.type.endswith("#not-logged-in"):
                return False
            raise
        return True

    async def account_key(self) -> str:
        if self._account_key is None:
            self._account_key = (await self._bootstrap()).account_key
        return self._account_key

    async def list_conversations(self, limit: int) -> list[ConversationRow]:
        sessions = parse_sessions(await self._request("sessions"))
        return self._rows(sessions[:limit], primary_session(sessions))

    async def all_conversations(self) -> list[ConversationRow]:
        sessions = parse_sessions(await self._request("sessions"))
        if sum(row.is_primary for row in sessions) != 1:
            raise protocol_changed("Muse does not list exactly one main chat")
        return self._rows(sessions, primary_session(sessions))

    @staticmethod
    def _rows(
        sessions: Sequence[SessionRow], primary: ConversationId | None
    ) -> list[ConversationRow]:
        return [
            ConversationRow(
                ConversationSummary(
                    row.summary.id,
                    terminal_safe(row.summary.title or "", 500) or None,
                    row.summary.updated_at,
                ),
                primary=row.summary.id == primary,
                pinned=row.pinned,
                unread=row.unread_count,
            )
            for row in sessions
        ]

    async def transcript(
        self, conversation: ConversationId | None, limit: int
    ) -> Transcript:
        payload = await self._request("history", history_query(limit, conversation))
        try:
            page = parse_history(payload, conversation)
        except MuseProblem as error:  # an unreadable reply fails that request alone
            raise RequestFailed(error.problem) from error
        transcript = page.transcript
        return Transcript(
            transcript.conversation,
            tuple(
                replace(message, text=terminal_safe(message.text, len(message.text)))
                for message in transcript.messages
            ),
            page.has_more,
        )

    async def search(self, query: SearchQuery, limit: int) -> list[SearchHit]:
        reply = await self._request(
            "chat_search", {"query": query.text, "limit": str(limit)}
        )
        return [
            replace(
                hit,
                conversation_title=terminal_safe(hit.conversation_title or "", 500)
                or None,
                snippet=terminal_safe(hit.snippet, len(hit.snippet)),
            )
            for hit in parse_search(reply)[:limit]
        ]

    async def read_feed(self, timezone: str):
        return parse_feed(await self._request("feed", {"timezone": timezone}))

    async def voices(self):
        return parse_voices(await self._request("voices"))

    async def read_json(
        self, name: str, params: Mapping[str, object] | None = None, *, suffix: str = ""
    ) -> object:
        """The JSON reply of a read route in ``ROUTES``, for a module that parses its own."""
        if ROUTES[name].effect != Effect.READ:
            raise unexpected(f"{ROUTES[name].path} is not a read")
        return await self._request(name, params, suffix=suffix)

    async def write(self, name: str, *, suffix: str = "") -> None:
        """Send the change ``name`` once, without a body; the reply is not read.

        ``NotSent`` only when no connection could be opened, or inside a ``session()``. The
        read path is not used: it turns a ``protocol-changed`` reply to a change that was
        sent into ``NotSent``.
        """
        if ROUTES[name].effect != Effect.MUTATE:
            raise unexpected(f"{ROUTES[name].path} is not a change")
        await self._with_retries(name, None, REPLY_MAX, suffix=suffix)

    async def delete_conversation(self, conversation: ConversationId) -> DeleteReply:
        """Send the deletion once. ``NotSent`` as for ``write``; any other failure may have worked."""
        result = await self._with_retries(
            "session_delete",
            {"method": "/api/session/delete", "session_id": conversation.value},
            REPLY_MAX,
            any_status=True,
        )
        return parse_delete_reply(result)

    async def list_library(
        self, view: LibraryView, limit: int, offset: int
    ) -> LibraryPage:
        if view is LibraryView.SPACES:
            payload = await self._request("spaces", suffix=_SPACES_QUERY)
            items = parse_spaces(payload)
            return LibraryPage(items, False, len(items), len(items))
        payload = await self._request(
            "fs_library", library_request(view, limit, offset)
        )
        return parse_library(payload, view)

    async def list_folder(self, path: WorkspacePath) -> tuple[WorkspaceEntry, ...]:
        return parse_listing(await self._request("fs_list", {"path": path.text}), path)

    async def stat(self, path: WorkspacePath) -> WorkspaceEntry:
        return parse_stat(await self._request("fs_stat", {"path": path.text}))

    async def read_bytes(self, ref: MediaRef, max_bytes: int) -> bytes:
        if isinstance(ref, SignedUrl):
            raise invalid_input("file reference is not supported")
        if not isinstance(ref, WorkspaceFile):
            raise invalid_input("file reference is not supported")
        info = await self.stat(ref.path)
        if info.kind is not EntryKind.FILE:
            raise invalid_input("workspace path is not a file")
        if cast(int, info.size) > max_bytes:
            raise invalid_input("file exceeds the allowed download size")
        data = await self._request_bytes(
            "fs_raw", None, max_bytes, suffix="/" + ref.path.url_path()
        )
        if len(data) != info.size:
            raise capture_failed("the downloaded file size did not match its listing")
        return data
