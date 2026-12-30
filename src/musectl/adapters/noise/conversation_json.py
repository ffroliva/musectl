"""Parse Muse's conversation JSON replies into conversation values."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from musectl.adapters.noise.rpc import RpcResult
from musectl.domain.conversation import (
    ConversationId,
    ConversationSummary,
    DeleteReply,
    MediaLink,
    Message,
    MessageRole,
    Transcript,
)
from musectl.domain.library import WorkspacePath, millis_to_datetime
from musectl.domain.problem import MuseProblem, not_found, protocol_changed
from musectl.domain.search import SearchHit

_SESSIONS = "session list"
_HISTORY = "chat history"
_SUBSCRIBE = "subscribe"
_SEARCH = "chat search"
_MISSING_CODES = ("not_found", "no_such", "unknown_session")
_BUSY = frozenset({"active", "running", "pending"})
_MEDIA_KINDS = ("image", "video", "audio")
_URL_TAIL = re.compile(r"[?#]")
_HTTP_PREFIX = re.compile(r"https?://", re.IGNORECASE | re.ASCII)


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
    try:
        return millis_to_datetime(_opt(source, key, int, route))
    except ValueError:
        raise _shape(route) from None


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


def parse_delete_reply(reply: RpcResult) -> DeleteReply:
    """Read what Muse answered; an unreadable success is a changed protocol."""
    accepted_status = 200 <= reply.status < 300
    try:
        payload = reply.json()
    except MuseProblem:
        if accepted_status:
            raise
        payload = None
    ok = payload.get("ok") if isinstance(payload, dict) else None
    if accepted_status and ok is True:
        return DeleteReply.ACCEPTED
    if accepted_status and ok is not False:
        raise _shape("/session/delete")
    error = payload.get("error") if isinstance(payload, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return DeleteReply.CONFLICT if code == "conflict" else DeleteReply.REFUSED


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


def _resource_media(resources: list[Any]) -> list[tuple[str, object, str, bool]]:
    candidates: list[tuple[str, object, str, bool]] = []
    for item in resources:
        if isinstance(item, dict):
            label = item.get("kind") or item.get("mime_type") or "file"
            candidates.append(
                (
                    str(label).split("/")[0],
                    item.get("uri") or item.get("path"),
                    "resource",
                    bool(item.get("missing")),
                )
            )
        else:
            candidates.append(("file", None, "unknown", False))
    return candidates


def _data_media(data: object) -> list[tuple[str, object, str, bool]]:
    candidates: list[tuple[str, object, str, bool]] = []
    if not isinstance(data, dict):
        return [("file", data, "unknown", False)] if data else []
    for key, kind in (("images", "image"), ("videos", "video")):
        rows = data.get(key, [])
        if isinstance(rows, list):
            candidates.extend(
                (kind, row.get("path"), "generated", bool(row.get("missing")))
                if isinstance(row, dict)
                else (kind, row, "unknown", False)
                for row in rows
            )
        elif key in data:
            candidates.append((kind, rows, "unknown", False))
    for key, kind in (("audio", "audio"), ("file", "file")):
        row = data.get(key)
        if isinstance(row, dict):
            candidates.append(
                (kind, row.get("path"), "generated", bool(row.get("missing")))
            )
        elif key in data:
            candidates.append((kind, row, "unknown", False))
    known = {"images", "videos", "audio", "file", "fallback_text"}
    candidates.extend(
        ("file", value, "unknown", False)
        for key, value in data.items()
        if key not in known and _contains_media_path(value)
    )
    return candidates


def _payload_media(payload: Mapping[str, Any]) -> list[tuple[str, object, str, bool]]:
    candidates = _data_media(payload.get("data", {}))
    image_path = payload.get("image_path")
    if image_path:
        candidates.insert(0, ("image", image_path, "generated", False))
    return candidates


def _media_candidates(
    event: Mapping[str, Any],
) -> list[tuple[str, object, str, bool]] | None:
    resources = event.get("resources", [])
    payload = event.get("payload", {})
    if not isinstance(resources, list) or not isinstance(payload, dict):
        return None
    return _resource_media(resources) + _payload_media(payload)


def _contains_media_path(value: object) -> bool:
    if isinstance(value, dict):
        return any(key in value for key in ("path", "uri", "media_handle", "handle"))
    return isinstance(value, list) and any(_contains_media_path(item) for item in value)


def _media(
    event: Mapping[str, Any],
) -> tuple[tuple[MediaLink, ...], int, tuple[str | None, ...]]:
    candidates = _media_candidates(event)
    if candidates is None:
        return (), 1, ()
    links: dict[str, MediaLink] = {}
    videos: list[str | None] = []
    unknown = 0
    for kind, raw, source_kind, missing in candidates:
        source = _candidate_source(kind, raw, source_kind)
        if source is None:
            unknown += 1
            continue
        if (kind, source_kind) == ("video", "generated"):
            confirmed = not missing and event.get("role") == "assistant"
            videos.append(source if confirmed else None)
        # One file named twice in an event keeps its first kind and is missing if either says so.
        first = links.get(source)
        if first is None:
            links[source] = MediaLink(kind.split("/")[0], source, missing)
        elif missing:
            links[source] = MediaLink(first.kind, source, True)
    return tuple(links.values()), unknown, tuple(videos)


def _candidate_source(kind: str, raw: object, source_kind: str) -> str | None:
    """The workspace path one media candidate names, or None when its form is unknown."""
    if source_kind == "unknown" or not isinstance(raw, str) or not raw:
        return None
    if source_kind == "resource" and kind not in _MEDIA_KINDS:
        return None
    source = _normalise_media_source(raw)
    if source is None:
        return None
    try:
        WorkspacePath.parse(source)
    except MuseProblem:
        return None
    return source


def _normalise_media_source(raw: str) -> str | None:
    value = raw.removeprefix("sandbox:")
    if _HTTP_PREFIX.match(value):
        value = _URL_TAIL.split(value, maxsplit=1)[0]
    source = value.lstrip("/")
    return source if source.startswith("workspace/") else None


def _message(event: object, route: str = _HISTORY) -> Message:
    if not isinstance(event, dict):
        raise _shape(route)
    payload = _opt(event, "payload", dict, route) or {}
    role = _req(event, "role", str, route)
    text = (
        _opt(event, "display_text", str, route)
        or _opt(payload, "content", str, route)
        or ""
    )
    ready = _opt(event, "display_text_ready", bool, route)
    resources = _opt(event, "resources", list, route) or []
    media, unknown, videos = _media(
        {"resources": resources, "payload": payload, "role": role}
    )
    return Message(
        id=_req(event, "message_id", str, route),
        role=MessageRole(role) if role in ("user", "assistant") else MessageRole.OTHER,
        text=text,
        media=media,
        created_at=_time(event, "occurred_at_ms", route),
        complete=True if ready is None else ready,
        # payload.chat_event_seq orders a conversation; the top-level seq does not.
        event_seq=_opt(payload, "chat_event_seq", int, route),
        unknown_media=unknown,
        generated_videos=videos,
    )


def parse_history(payload: object, conversation: ConversationId | None) -> HistoryPage:
    """Parse `/chat/history` into messages ordered by chat_event_seq."""
    result = _result(payload, _HISTORY)
    has_more = _req(result, "has_more", bool, _HISTORY)
    revision = result.get("transcript_revision")
    if not (_is(revision, int) or isinstance(revision, str)):
        raise _shape(_HISTORY)
    events = _req(result, "chat_events", list, _HISTORY)
    unique: dict[str, Message] = {}
    for event in events:
        message = _message(event)
        previous = unique.get(message.id)
        if previous is not None:
            by_source = {link.source: link for link in previous.media}
            by_source.update({link.source: link for link in message.media})
            message = replace(
                message,
                media=tuple(by_source.values()),
                unknown_media=max(previous.unknown_media, message.unknown_media),
                # A generated update can confirm a missing clip. A resource cannot.
                generated_videos=max(
                    message.generated_videos, previous.generated_videos, key=len
                ),
            )
        unique[message.id] = message
    ordered = sorted(
        unique.values(), key=lambda m: (m.event_seq is None, m.event_seq or 0)
    )
    return HistoryPage(
        Transcript(conversation, tuple(ordered)), has_more, str(revision)
    )


def parse_search(payload: object) -> tuple[SearchHit, ...]:
    """Parse `/chat/search`, in Muse's order. This reply has no `result` around it."""
    if not isinstance(payload, dict):
        raise _shape(_SEARCH)
    return tuple(map(_search_hit, _req(payload, "hits", list, _SEARCH)))


def _search_hit(raw: object) -> SearchHit:
    if not isinstance(raw, dict):
        raise _shape(_SEARCH)
    session = _req(raw, "session", dict, _SEARCH)
    message = _message(raw.get("chat_event"), _SEARCH)
    return SearchHit(
        _req(session, "session_id", str, _SEARCH),
        _opt(session, "title", str, _SEARCH),
        message.id,
        message.role,
        message.created_at,
        _req(raw, "snippet", str, _SEARCH),
        tuple(dict.fromkeys(link.kind for link in message.media)),
        removed=False,
    )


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
