"""Pure conversation values used by history readers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from musectl.domain.problem import invalid_input

MAIN_CHAT_KEY = ""
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")


@dataclass(frozen=True)
class ConversationId:
    value: str

    @classmethod
    def parse(cls, text: str) -> ConversationId:
        if not isinstance(text, str) or _ID.fullmatch(text) is None:
            rule = "conversation id must contain 1–128 ASCII letters, digits, _, ., :, or -"
            raise invalid_input(rule)
        return cls(text)


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    OTHER = "other"


@dataclass(frozen=True)
class MediaLink:
    kind: str
    source: str


@dataclass(frozen=True)
class Message:
    id: str
    role: MessageRole
    text: str
    media: tuple[MediaLink, ...]
    created_at: datetime | None
    complete: bool = True
    stream_seq: int | None = None


@dataclass(frozen=True)
class ConversationSummary:
    id: ConversationId | None
    title: str | None
    updated_at: datetime | None


@dataclass(frozen=True)
class Transcript:
    conversation: ConversationId | None
    messages: tuple[Message, ...]


@dataclass(frozen=True)
class Cursor:
    stream_seq: int = 0
    chat_event_seq: int = 0
    last_message_id: str | None = None

    def __post_init__(self) -> None:
        if self.stream_seq < 0 or self.chat_event_seq < 0:
            raise ValueError("cursor sequence values must be non-negative")

    def advanced_to(self, other: Cursor) -> Cursor:
        stream = max(self.stream_seq, other.stream_seq)
        events = max(self.chat_event_seq, other.chat_event_seq)
        last = (
            other.last_message_id
            if other.stream_seq >= self.stream_seq
            else self.last_message_id
        )
        return Cursor(stream, events, last)
