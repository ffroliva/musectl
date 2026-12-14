"""Parse Muse's conversation JSON replies into conversation values."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from musectl.domain.conversation import (
    ConversationId,
    ConversationSummary,
    Cursor,
    MediaLink,
    Message,
    MessageRole,
    Transcript,
)
from musectl.domain.problem import MuseProblem, not_found, protocol_changed

_SESSIONS = "session list"
_HISTORY = "chat history"
_SUBSCRIBE = "subscribe"
_MISSING_CODES = ("not_found", "no_such", "unknown_session")
_BUSY = frozenset({"active", "running", "pending"})
_MEDIA_KINDS = ("image", "video", "audio")
_URL_TAIL = re.compile(r"[?#]")


@dataclass(frozen=True)
class SessionRow:
    summary: ConversationSummary
    is_primary: bool
    is_thread: bool
    archived: bool
    pinned: bool
    unread_count: int


@dataclass(frozen=True)
class HistoryPage:
    transcript: Transcript
    has_more: bool
    revision: str


def _shape(route: str) -> MuseProblem:
    return protocol_changed(f"{route} reply has an unexpected shape")


def _is(value: object, kind: type) -> bool:
    return isinstance(value, kind) and not (kind is int and isinstance(value, bool))


def _req(source: Mapping[str, Any], key: str, kind: type, route: str) -> Any:
    value = source.get(key)
    if not _is(value, kind):
        raise _shape(route)
    return value


def _opt(source: Mapping[str, Any], key: str, kind: type, route: str) -> Any:
    value = source.get(key)
    if value is not None and not _is(value, kind):
        raise _shape(route)
    return value


def _result(payload: object, route: str) -> Mapping[str, Any]:
    """Return `result` of a successful reply; map a failed reply to a problem."""
    if not isinstance(payload, dict):
        raise _shape(route)
    ok = payload.get("ok")
    if ok is False:
        error = payload.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, str) and any(m in code.lower() for m in _MISSING_CODES):
            raise not_found(f"{route} reply reports a missing conversation")
        raise _shape(route)
    if ok is not True:
        raise _shape(route)
    return _req(payload, "result", dict, route)


def _time(source: Mapping[str, Any], key: str, route: str) -> datetime | None:
    ms = _opt(source, key, int, route)
    if ms is None or ms < 0:
        return None
    return datetime.fromtimestamp(ms / 1000, UTC)


def _row(raw: object) -> SessionRow:
    if not isinstance(raw, dict):
        raise _shape(_SESSIONS)
    text = _req(raw, "session_id", str, _SESSIONS)
    try:
        conversation = ConversationId.parse(text)
    except MuseProblem:
        raise _shape(_SESSIONS) from None
    title = _req(raw, "title", str, _SESSIONS)
    summary = ConversationSummary(
        conversation, title or None, _time(raw, "updated_at_ms", _SESSIONS)
    )
    return SessionRow(
        summary,
        _req(raw, "is_primary", bool, _SESSIONS),
        _req(raw, "is_thread", bool, _SESSIONS),
        _req(raw, "archived", bool, _SESSIONS),
        _req(raw, "pinned", bool, _SESSIONS),
        _req(raw, "unread_count", int, _SESSIONS),
    )


def parse_sessions(payload: object) -> tuple[SessionRow, ...]:
    """Parse `/api/session/list`: primary first, then pinned, then most recent."""
    rows = [
        _row(raw)
        for raw in _req(_result(payload, _SESSIONS), "sessions", list, _SESSIONS)
    ]

    def stamp(row: SessionRow) -> float:
        updated = row.summary.updated_at
        return -updated.timestamp() if updated else float("inf")

    rows.sort(key=lambda r: (not r.is_primary, not r.pinned, stamp(r)))
    return tuple(rows)


def primary_session(rows: Iterable[SessionRow]) -> ConversationId | None:
    return next((r.summary.id for r in rows if r.is_primary), None)


def history_query(
    limit: int, conversation: ConversationId | None, max_bytes: int = 4_000_000
) -> dict[str, str]:
    query = {
        "limit": str(limit),
        "max_bytes": str(max_bytes),
        "transcript_mode": "messages",
    }
    if conversation is not None:
        query["session_id"] = conversation.value
    return query


def _media(resources: list[Any]) -> tuple[MediaLink, ...]:
    links = []
    for item in resources:
        if not isinstance(item, dict):
            continue
        label = next(
            (
                item[k]
                for k in ("kind", "type", "mime_type")
                if isinstance(item.get(k), str)
            ),
            "",
        )
        head = label.split("/")[0]
        kind = head if head in _MEDIA_KINDS else "file"
        raw = next(
            (
                item[k]
                for k in ("path", "media_handle", "handle")
                if isinstance(item.get(k), str) and item[k]
            ),
            "",
        )
        source = _URL_TAIL.split(raw, maxsplit=1)[0]
        if source:
            links.append(MediaLink(kind, source))
    return tuple(links)


def _message(event: object) -> Message:
    if not isinstance(event, dict):
        raise _shape(_HISTORY)
    payload = _opt(event, "payload", dict, _HISTORY) or {}
    role = _req(event, "role", str, _HISTORY)
    text = (
        _opt(event, "display_text", str, _HISTORY)
        or _opt(payload, "content", str, _HISTORY)
        or ""
    )
    ready = _opt(event, "display_text_ready", bool, _HISTORY)
    return Message(
        id=_req(event, "message_id", str, _HISTORY),
        role=MessageRole(role) if role in ("user", "assistant") else MessageRole.OTHER,
        text=text,
        media=_media(_opt(event, "resources", list, _HISTORY) or []),
        created_at=_time(event, "occurred_at_ms", _HISTORY),
        complete=True if ready is None else ready,
        # The field holds the event's payload.chat_event_seq, not the top-level seq.
        stream_seq=_opt(payload, "chat_event_seq", int, _HISTORY),
    )


def parse_history(payload: object, conversation: ConversationId | None) -> HistoryPage:
    """Parse `/chat/history` into messages ordered by chat_event_seq."""
    result = _result(payload, _HISTORY)
    has_more = _req(result, "has_more", bool, _HISTORY)
    revision = result.get("transcript_revision")
    if not (_is(revision, int) or isinstance(revision, str)):
        raise _shape(_HISTORY)
    events = _req(result, "chat_events", list, _HISTORY)
    unique = {m.id: m for m in map(_message, events)}
    ordered = sorted(
        unique.values(), key=lambda m: (m.stream_seq is None, m.stream_seq or 0)
    )
    return HistoryPage(
        Transcript(conversation, tuple(ordered)), has_more, str(revision)
    )


def transcript_cursor(transcript: Transcript) -> Cursor:
    """Cursor at the end of the longest prefix of complete messages."""
    prefix: list[Message] = []
    for message in transcript.messages:
        if not message.complete:
            break
        prefix.append(message)
    if not prefix:
        return Cursor()
    last = prefix[-1]
    return Cursor(0, last.stream_seq or 0, last.id)


def is_busy(events: Iterable[Mapping[str, Any]]) -> bool:
    """True when the latest `task.status` event reports work in progress."""
    status = ""
    for event in events:
        if not isinstance(event, dict):
            raise _shape(_SUBSCRIBE)
        if event.get("event") == "task.status":
            body = _req(event, "payload", dict, _SUBSCRIBE)
            status = _req(body, "status", str, _SUBSCRIBE).lower()
    return status in _BUSY
