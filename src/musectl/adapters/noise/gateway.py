"""Application ports backed by the read-only Hatch WebSocket service."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping

from musectl.adapters.noise.bootstrap import HatchBootstrap, UrllibBootstrap, bootstrap
from musectl.adapters.noise.connection import Endpoint, HatchConnection
from musectl.adapters.noise.conversation_json import (
    history_query,
    parse_history,
    parse_sessions,
    primary_session,
)
from musectl.adapters.noise.feed_json import parse_feed
from musectl.adapters.noise.mapping import Flow
from musectl.adapters.noise.rpc import ROUTES, call
from musectl.adapters.noise.terminal import terminal_safe
from musectl.adapters.noise.wire import Header
from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    ConversationSummary,
    Message,
    Transcript,
)
from musectl.domain.problem import MuseProblem, NotSent

_HATCH = Endpoint()
BootstrapFactory = Callable[[str], Awaitable[HatchBootstrap]]
ConnectionFactory = Callable[..., Awaitable[HatchConnection]]


async def _default_bootstrap(cookies: str) -> HatchBootstrap:
    return await bootstrap(UrllibBootstrap(cookies))


class NoiseGateway:
    """One bootstrap and WebSocket connection per read operation."""

    def __init__(
        self,
        cookie_header: str | Callable[[], str],
        bootstrap_factory: BootstrapFactory = _default_bootstrap,
        open_connection: ConnectionFactory = HatchConnection.open,
        endpoint: Endpoint = _HATCH,
    ) -> None:
        self._endpoint = endpoint
        self._cookies = cookie_header
        self._bootstrap_factory = bootstrap_factory
        self._open_connection = open_connection
        self._account_key: str | None = None

    async def _bootstrap(self) -> HatchBootstrap:
        cookies = self._cookies() if callable(self._cookies) else self._cookies
        return await self._bootstrap_factory(cookies)

    async def _open(self) -> tuple[HatchBootstrap, HatchConnection]:
        boot = await self._bootstrap()
        self._account_key = boot.account_key
        # The page's gatewayUrl names a per-VM host that public DNS does not resolve;
        # the browser connects to the fixed Hatch endpoint and names the VM in vm_id.
        connection = await self._open_connection(
            boot.socket_params(),
            flow=Flow(),
            locale=boot.locale,
            endpoint=self._endpoint,
        )
        return boot, connection

    async def _request(self, name: str, params: Mapping[str, object] | None = None):
        _, connection = await self._open()
        try:
            async with connection:
                result = await call(
                    connection,
                    ROUTES[name],
                    params,
                    headers=(Header("Accept-Encoding", "identity"),),
                )
                if any(
                    header.key.lower() == "content-encoding"
                    and header.value.lower() != "identity"
                    for header in result.headers
                ):
                    from musectl.domain.problem import protocol_changed

                    raise protocol_changed("Muse returned an encoded response")
                result.ok(connection._flow, ROUTES[name])
                return result.json()
        except MuseProblem as error:
            slug = error.problem.type.rsplit("#", 1)[-1]
            if slug in {"network", "protocol-changed"} and not isinstance(
                error, NotSent
            ):
                raise NotSent(error.problem) from error
            raise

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
        payload = await self._request("sessions")
        sessions = parse_sessions(payload)
        primary = primary_session(sessions)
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
            for row in sessions[:limit]
        ]

    async def transcript(
        self, conversation: ConversationId | None, limit: int
    ) -> Transcript:
        payload = await self._request("history", history_query(limit, conversation))
        page = parse_history(payload, conversation)
        transcript = page.transcript
        return Transcript(
            transcript.conversation,
            tuple(
                Message(
                    message.id,
                    message.role,
                    terminal_safe(message.text, len(message.text)),
                    message.media,
                    message.created_at,
                    message.complete,
                    message.event_seq,
                )
                for message in transcript.messages
            ),
            page.has_more,
        )

    async def read_feed(self, timezone: str):
        return parse_feed(await self._request("feed", {"timezone": timezone}))
