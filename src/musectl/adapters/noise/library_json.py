"""Pure parsers from Muse workspace and library JSON replies to domain types.

A reply that does not have the expected shape raises ``protocol_changed``;
server-supplied values never appear in problem details.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from musectl.domain.library import (
    EntryKind,
    LibraryItem,
    LibraryPage,
    LibraryView,
    WorkspaceEntry,
    WorkspaceFile,
    WorkspacePath,
    millis_to_datetime,
)
from musectl.domain.media_filter import AUDIO, media_type
from musectl.domain.problem import MuseProblem, not_found, protocol_changed

_LIBRARY = "/fs/library"
_LIST = "/fs/list"
_STAT = "/fs/stat"
_SPACES = "/spaces/v2"
_READ = "/fs/read"

_PRESETS = {
    LibraryView.IMAGES: "media",
    LibraryView.VIDEOS: "media",
    LibraryView.AUDIO: "media",
    LibraryView.DOCUMENTS: "artifacts",
}
_MEDIA_KINDS = {
    LibraryView.IMAGES: "image",
    LibraryView.VIDEOS: "video",
    LibraryView.AUDIO: "audio",
}
_NOT_FOUND_CODE = re.compile(r"not_found|enoent|no_such", re.IGNORECASE)


@dataclass(frozen=True)
class ReadChunk:
    """A decoded slice of a workspace file."""

    data: bytes
    eof: bool
    offset: int


def library_request(view: LibraryView, limit: int, offset: int = 0) -> dict[str, Any]:
    """Build the ``/fs/library`` request body for ``view``."""
    preset = _PRESETS.get(view)
    if preset is None:
        raise ValueError(f"view {view.value!r} is served by another route")
    return {"limit": limit, "offset": offset, "preset": preset}


def parse_library(payload: object, view: LibraryView) -> LibraryPage:
    """Parse a ``/fs/library`` reply, keeping the entries that belong to ``view``."""
    result = _result(payload, _LIBRARY)
    raw_entries = _field(result, "entries", list, _LIBRARY)
    items: list[LibraryItem] = []
    for raw in raw_entries:
        entry = _as_dict(raw, _LIBRARY)
        media = _optional_dict(entry, "media", _LIBRARY)
        media_kind = _field(media, "kind", str, _LIBRARY) if media else None
        name = _field(entry, "name", str, _LIBRARY)
        if not _belongs_to_view(view, media_kind, media, name):
            continue
        path = _field(entry, "path", str, _LIBRARY)
        chat = _optional_dict(entry, "source_chat", _LIBRARY)
        items.append(
            LibraryItem(
                id=path,
                view=view,
                title=name,
                created_at=_time(entry, "modified_ms", _LIBRARY),
                size=_field(entry, "size", int, _LIBRARY),
                mime_type=_field(media, "mime_type", str, _LIBRARY) if media else None,
                ref=WorkspaceFile(_path(path, _LIBRARY)),
                conversation_id=(
                    _field(chat, "session_id", str, _LIBRARY) if chat else None
                ),
            )
        )
    return LibraryPage(
        items=tuple(items),
        has_more=_field(result, "has_more", bool, _LIBRARY),
        total=_field(result, "total", int, _LIBRARY),
        raw_count=len(raw_entries),
    )


def _belongs_to_view(
    view: LibraryView, media_kind: str | None, media: dict[str, Any] | None, name: str
) -> bool:
    if view is LibraryView.AUDIO:
        return media_kind == AUDIO or (
            media is None and media_type(name, None, None) == AUDIO
        )
    expected = _MEDIA_KINDS.get(view)
    return expected is None or media_kind == expected


def parse_listing(payload: object, folder: WorkspacePath) -> tuple[WorkspaceEntry, ...]:
    """Parse a ``/fs/list`` reply, folders first and then by name."""
    body = _as_dict(payload, _LIST)
    entries: list[WorkspaceEntry] = []
    for raw in _field(body, "entries", list, _LIST):
        entry = _as_dict(raw, _LIST)
        try:
            path = folder.child(_field(entry, "name", str, _LIST))
        except MuseProblem:
            raise _shape(_LIST) from None
        modified = entry.get("modifiedAt")
        if modified is not None and not isinstance(modified, str):
            raise _shape(_LIST)
        entries.append(
            WorkspaceEntry(
                path=path,
                kind=EntryKind.from_wire(_field(entry, "type", str, _LIST)),
                size=_optional(entry, "size", int, _LIST),
                modified_at=_iso(modified),
                read_only=_optional(entry, "read_only", bool, _LIST) or False,
            )
        )
    entries.sort(key=lambda e: (e.kind is not EntryKind.FOLDER, e.path.name.casefold()))
    return tuple(entries)


def parse_stat(payload: object) -> WorkspaceEntry:
    """Parse a ``/fs/stat`` reply."""
    result = _result(payload, _STAT)
    return WorkspaceEntry(
        path=_path(_field(result, "path", str, _STAT), _STAT),
        kind=EntryKind.from_wire(_field(result, "kind", str, _STAT)),
        size=_field(result, "size", int, _STAT),
        modified_at=_time(result, "modified_ms", _STAT),
        read_only=_field(result, "read_only", bool, _STAT),
    )


def parse_spaces(payload: object) -> tuple[LibraryItem, ...]:
    """Parse a ``/spaces/v2`` reply; every element must carry an identifier."""
    items: list[LibraryItem] = []
    for raw in _field(_as_dict(payload, _SPACES), "spaces", list, _SPACES):
        space = _as_dict(raw, _SPACES)
        space_id = space.get("id", space.get("space_id"))
        if not isinstance(space_id, str):
            raise _shape(_SPACES)
        title = space.get("title", space.get("name"))
        items.append(
            LibraryItem(
                id=space_id,
                view=LibraryView.SPACES,
                title=title if isinstance(title, str) else None,
                created_at=None,
                size=None,
                mime_type=None,
                ref=None,
            )
        )
    return tuple(items)


def parse_read(payload: object) -> ReadChunk:
    """Parse a ``/fs/read`` reply and decode its base64 data."""
    result = _result(payload, _READ)
    try:
        data = base64.b64decode(
            _field(result, "data_base64", str, _READ), validate=True
        )
    except binascii.Error:
        raise _shape(_READ) from None
    return ReadChunk(
        data=data,
        eof=_field(result, "eof", bool, _READ),
        offset=_field(result, "offset", int, _READ),
    )


def _shape(route: str) -> MuseProblem:
    return protocol_changed(f"{route} reply has an unexpected shape")


def _as_dict(value: object, route: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _shape(route)
    return value


def _result(payload: object, route: str) -> dict[str, Any]:
    body = _as_dict(payload, route)
    ok = body.get("ok")
    if ok is True:
        return _as_dict(body.get("result"), route)
    if ok is False:
        error = body.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, str) and _NOT_FOUND_CODE.search(code):
            raise not_found(f"{route} target was not found")
    raise _shape(route)


def _time(body: dict[str, Any], key: str, route: str) -> datetime | None:
    try:
        return millis_to_datetime(_field(body, key, int, route))
    except ValueError:
        raise _shape(route) from None


def _field(body: dict[str, Any], key: str, kind: type, route: str) -> Any:
    value = body.get(key)
    # bool is an int subclass; an integer field must not accept it.
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise _shape(route)
    return value


def _optional(body: dict[str, Any], key: str, kind: type, route: str) -> Any:
    return None if body.get(key) is None else _field(body, key, kind, route)


def _optional_dict(body: dict[str, Any], key: str, route: str) -> dict[str, Any] | None:
    return None if body.get(key) is None else _as_dict(body[key], route)


def _path(text: str, route: str) -> WorkspacePath:
    try:
        return WorkspacePath.parse(text)
    except MuseProblem:
        raise _shape(route) from None


def _iso(text: str | None) -> datetime | None:
    if text is None:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None
