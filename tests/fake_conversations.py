"""In-memory stand-ins for the Noise conversation and session ports."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    ConversationSummary,
    MediaLink,
    Message,
    MessageRole,
    Transcript,
)
from musectl.domain.search import SearchHit, SearchQuery

ACCOUNT = "a" * 64
STAMP = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def message(
    ident: str,
    seq: int,
    text: str = "hello",
    *,
    role: MessageRole = MessageRole.USER,
    complete: bool = True,
    media: tuple[MediaLink, ...] = (),
) -> Message:
    return Message(ident, role, text, media, STAMP, complete, seq)


def row(
    ident: str | None,
    title: str | None = "A chat",
    *,
    primary: bool = False,
    pinned: bool = False,
    unread: int = 0,
) -> ConversationRow:
    summary = ConversationSummary(
        None if ident is None else ConversationId(ident), title, STAMP
    )
    return ConversationRow(summary, primary, pinned, unread)


class FakeConversations:
    """Answers both ports; every call is recorded before anything is returned."""

    def __init__(
        self,
        rows: list[ConversationRow] | None = None,
        messages: tuple[Message, ...] = (),
        account: str = ACCOUNT,
        session: bool = True,
        more: bool = False,
    ) -> None:
        self.rows = rows or []
        self.messages = messages
        self.account = account
        self.logged_in = session
        self.more = more
        self.error: BaseException | None = None
        self.list_error: BaseException | None = None
        self.calls: list[tuple[object, ...]] = []
        self.found: list[SearchHit] = []

    async def check_session(self) -> bool:
        self.calls.append(("check_session",))
        if self.error is not None:
            raise self.error
        return self.logged_in

    async def account_key(self) -> str:
        self.calls.append(("account_key",))
        return self.account

    @asynccontextmanager
    async def session(self) -> AsyncIterator[FakeConversations]:
        self.calls.append(("session",))
        yield self

    async def list_conversations(self, limit: int) -> list[ConversationRow]:
        self.calls.append(("list", limit))
        if self.list_error is not None:
            raise self.list_error
        return self.rows[:limit]

    async def search(self, query: SearchQuery, limit: int) -> list[SearchHit]:
        self.calls.append(("search", query.text, limit))
        return self.found[:limit]

    async def transcript(
        self, conversation: ConversationId | None, limit: int
    ) -> Transcript:
        self.calls.append(("transcript", conversation, limit))
        return Transcript(conversation, self.messages[-limit:], self.more)
