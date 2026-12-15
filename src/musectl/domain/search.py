"""Search text for the local message cache, and what a search finds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from musectl.domain.conversation import ConversationId, MessageRole
from musectl.domain.problem import invalid_input

QUERY_MAX = 200

ChatScope = ConversationId | Literal["main"] | None
"""The conversation a search looks in; ``None`` looks in every one."""


@dataclass(frozen=True)
class SearchQuery:
    text: str

    @classmethod
    def parse(cls, text: str) -> SearchQuery:
        stripped = text.strip() if isinstance(text, str) else ""
        if not 1 <= len(stripped) <= QUERY_MAX:
            raise invalid_input(f"search text must be 1 to {QUERY_MAX} characters")
        return cls(stripped)

    def fts(self) -> str:
        """Each word as an FTS5 string, so no character acts as query syntax."""
        return " ".join(
            '"' + word.replace('"', '""') + '"' for word in self.text.split()
        )


@dataclass(frozen=True)
class SearchHit:
    conversation_id: str | None  # None is the main chat
    conversation_title: str | None
    message_id: str
    role: MessageRole
    created_at: datetime | None
    snippet: str  # matched words in [brackets]
    media_kinds: tuple[str, ...]
    removed: bool  # Muse no longer returns the message
