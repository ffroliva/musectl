"""What a search asks for, in the local cache or on Muse, and what it finds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from musectl.domain.conversation import ConversationId, MessageRole
from musectl.domain.problem import invalid_input

QUERY_MAX = 200

ChatScope = ConversationId | Literal["main"] | None
"""The conversation a search looks in; ``None`` looks in every one."""


def _unusable(char: str) -> bool:
    """Controls other than whitespace, and surrogates no UTF-8 text can hold."""
    code = ord(char)
    return (
        (code < 0x20 and char not in "\t\n\r")
        or code == 0x7F
        or 0xD800 <= code <= 0xDFFF
    )


@dataclass(frozen=True)
class SearchQuery:
    text: str

    @classmethod
    def parse(cls, text: str) -> SearchQuery:
        stripped = text.strip() if isinstance(text, str) else ""
        if not 1 <= len(stripped) <= QUERY_MAX:
            raise invalid_input(f"search text must be 1 to {QUERY_MAX} characters")
        if any(_unusable(char) for char in stripped):
            raise invalid_input(
                "search text must not hold control characters or lone surrogates"
            )
        return cls(stripped)

    def fts(self) -> str:
        """Each word as an FTS5 string, so no character acts as query syntax."""
        # A word with no letter or digit holds no token and is dropped.
        return " ".join(
            '"' + word.replace('"', '""') + '"'
            for word in self.text.split()
            if any(char.isalnum() for char in word)
        )


@dataclass(frozen=True)
class SearchHit:
    conversation_id: str | None  # None is the main chat, in the cache only
    conversation_title: str | None
    message_id: str
    role: MessageRole
    created_at: datetime | None
    snippet: str  # from the cache, matched words in [brackets]
    media_kinds: tuple[str, ...]
    removed: bool  # Muse no longer returns the message
