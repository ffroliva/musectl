"""Pure conversation values used by history readers."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from musectl.domain.problem import MuseProblem, invalid_input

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


class ChatChoice(StrEnum):
    """The chats a prompt can go to without naming an id."""

    MAIN = "main"
    NEW = "new"  # a new side chat, created by the prompt


type ChatTarget = ChatChoice | ConversationId


def parse_chat_target(text: str) -> ChatTarget:
    """``main``, ``new`` or a conversation id, as ``--chat`` takes it."""
    if text in ChatChoice:
        return ChatChoice(text)
    try:
        return ConversationId.parse(text)
    except MuseProblem as exc:
        raise invalid_input(
            "--chat takes main, new or a conversation id from `musectl chat list`"
        ) from exc


def name_chat(
    exc: MuseProblem, target: ChatTarget, chat: ConversationId | None
) -> None:
    """Add to ``exc`` the side chat that a prompt which may have been sent went to."""
    if target is ChatChoice.MAIN:
        return
    exc.chat = chat
    where = (
        f"side chat {chat.value}"
        if chat
        else "a new side chat; see `musectl chat list`"
    )
    exc.problem = replace(
        exc.problem, detail=f"{exc.problem.detail}; the prompt went to {where}"
    )


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    OTHER = "other"


@dataclass(frozen=True)
class MediaLink:
    kind: str
    source: str
    missing: bool = False


@dataclass(frozen=True)
class Message:
    id: str
    role: MessageRole
    text: str
    media: tuple[MediaLink, ...]
    created_at: datetime | None
    complete: bool = True
    # Position in the conversation (Muse's chat_event_seq): strictly increasing, with gaps.
    event_seq: int | None = None
    unknown_media: int = 0
    # Each generated video entry retains its confirmed assistant path or None if unconfirmed.
    generated_videos: tuple[str | None, ...] = ()


@dataclass(frozen=True)
class ConversationSummary:
    id: ConversationId | None
    title: str | None
    updated_at: datetime | None


@dataclass(frozen=True)
class ConversationRow:
    """One line of a conversation list: the summary and what the list shows beside it."""

    summary: ConversationSummary
    primary: bool = False
    pinned: bool = False
    unread: int = 0


class DeleteReply(StrEnum):
    """What Muse answered to a request to delete a chat."""

    ACCEPTED = "accepted"
    CONFLICT = "conflict"  # an answer in the chat is still running
    REFUSED = "refused"


@dataclass(frozen=True)
class Transcript:
    conversation: ConversationId | None
    messages: tuple[Message, ...]
    more: bool = False  # the history read reported earlier messages it did not return


@dataclass(frozen=True)
class Cursor:
    """How far a conversation is read: the last finalized message's event_seq."""

    event_seq: int = 0
    last_message_id: str | None = None

    def __post_init__(self) -> None:
        if self.event_seq < 0:
            raise ValueError("cursor event_seq must be non-negative")

    def advanced_to(self, other: Cursor) -> Cursor:
        """Never moves backwards."""
        return other if other.event_seq >= self.event_seq else self


def transcript_cursor(transcript: Transcript) -> Cursor:
    """Cursor at the last complete message with a sequence, before any incomplete one.

    Messages without an ``event_seq`` sort last and never move the cursor.
    """
    last: Message | None = None
    for message in sorted(transcript.messages, key=lambda m: m.event_seq is None):
        if not message.complete:
            break
        if message.event_seq is not None:
            last = message
    return Cursor() if last is None else Cursor(last.event_seq or 0, last.id)


@dataclass(frozen=True)
class SyncMark:
    """What ``chat sync --all`` recorded for a conversation: its listed time when it
    last synced it (``None`` before, or when the time was unknown), and whether the
    latest attempt failed."""

    updated_at: datetime | None
    failed: bool = False
