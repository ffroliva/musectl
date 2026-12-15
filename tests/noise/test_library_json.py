from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any

import pytest

from musectl.adapters.noise.library_json import (
    ReadChunk,
    library_request,
    parse_library,
    parse_listing,
    parse_read,
    parse_spaces,
    parse_stat,
)
from musectl.domain.library import (
    EntryKind,
    LibraryPage,
    LibraryView,
    WorkspaceFile,
    WorkspacePath,
)
from musectl.domain.problem import MuseProblem


def _media(kind: str = "image", mime: str = "image/png") -> dict:
    return {
        "kind": kind,
        "mime_type": mime,
        "resource_id": "r",
        "variants": {"original": "https://cdn.example/x?sig=secret"},
    }


def _lib_entry(name: str, kind: str | None = "image", /, **extra: object) -> dict:
    entry: dict = {
        "name": name,
        "path": f"media/{name}",
        "size": 12,
        "modified_ms": 1_700_000_000_123,
    }
    if kind is not None:
        entry["media"] = _media(kind, f"{kind}/x")
    entry.update(extra)
    return entry


def _lib(entries: list[Any], /, **extra: object) -> dict:
    result = {"entries": entries, "has_more": True, "total": 7}
    result.update(extra)
    return {"ok": True, "result": result}


def _problem_type(exc: pytest.ExceptionInfo[MuseProblem]) -> str:
    return exc.value.problem.type.rsplit("#", 1)[-1]


def _assert_shape(exc: pytest.ExceptionInfo[MuseProblem], route: str) -> None:
    assert _problem_type(exc) == "protocol-changed"
    assert exc.value.problem.detail == f"{route} reply has an unexpected shape"


# --- library_request -------------------------------------------------------


@pytest.mark.parametrize(
    ("view", "preset"),
    [
        (LibraryView.IMAGES, "media"),
        (LibraryView.VIDEOS, "media"),
        (LibraryView.AUDIO, "media"),
        (LibraryView.DOCUMENTS, "artifacts"),
    ],
)
def test_library_request_presets(view: LibraryView, preset: str) -> None:
    assert library_request(view, 20, 40) == {
        "limit": 20,
        "offset": 40,
        "preset": preset,
    }


def test_library_request_offset_defaults_to_zero() -> None:
    assert library_request(LibraryView.IMAGES, 5)["offset"] == 0


@pytest.mark.parametrize(
    "view", [LibraryView.SPACES, LibraryView.PODCASTS, LibraryView.FILES]
)
def test_library_request_other_views_refused(view: LibraryView) -> None:
    with pytest.raises(ValueError, match="other route"):
        library_request(view, 5)


# --- parse_library ---------------------------------------------------------


def test_parse_library_builds_items() -> None:
    entry = _lib_entry("sunset.png", source_chat={"session_id": "chat-1"})
    page = parse_library(_lib([entry]), LibraryView.IMAGES)
    assert isinstance(page, LibraryPage)
    assert page.has_more is True
    assert page.total == 7
    (item,) = page.items
    assert item.id == "media/sunset.png"
    assert item.view is LibraryView.IMAGES
    assert item.title == "sunset.png"
    assert item.created_at == datetime(2023, 11, 14, 22, 13, 20, 123000, tzinfo=UTC)
    assert item.size == 12
    assert item.mime_type == "image/x"
    assert item.ref == WorkspaceFile(WorkspacePath.parse("media/sunset.png"))
    assert item.conversation_id == "chat-1"
    assert "secret" not in repr(item)


def test_parse_library_without_optional_blocks() -> None:
    page = parse_library(_lib([_lib_entry("a.txt", None)]), LibraryView.DOCUMENTS)
    (item,) = page.items
    assert item.mime_type is None
    assert item.conversation_id is None


@pytest.mark.parametrize(
    ("view", "kept"),
    [
        (LibraryView.IMAGES, ["i"]),
        (LibraryView.VIDEOS, ["v"]),
        (LibraryView.AUDIO, ["a.mp3"]),
        (LibraryView.DOCUMENTS, ["i", "v", "a.mp3", "d"]),
        (LibraryView.FILES, ["i", "v", "a.mp3", "d"]),
    ],
)
def test_parse_library_filters_by_view(view: LibraryView, kept: list[str]) -> None:
    entries = [
        _lib_entry("i", "image"),
        _lib_entry("v", "video"),
        _lib_entry("a.mp3", None),
        _lib_entry("d", None),
    ]
    page = parse_library(_lib(entries), view)
    assert [i.title for i in page.items] == kept


def test_parse_library_ignores_unknown_keys() -> None:
    entry = _lib_entry("a.png", extra_key=1)
    assert len(parse_library(_lib([entry], more=1), LibraryView.IMAGES).items) == 1


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"ok": True},
        {"ok": True, "result": []},
        {"ok": "yes", "result": {}},
        {"result": {"entries": [], "has_more": False, "total": 0}},
        _lib([], has_more="no"),
        _lib([], total="1"),
        _lib([], total=True),
        _lib([], entries="x"),
        _lib(["x"]),
        _lib([_lib_entry("a", None, name=3)]),
        _lib([_lib_entry("a", None, size="1")]),
        _lib([_lib_entry("a", None, modified_ms=1.5)]),
        _lib([_lib_entry("a", None, path="../x")]),
        _lib([_lib_entry("a", None, path=3)]),
        _lib([_lib_entry("a", "image", media="x")]),
        _lib([_lib_entry("a", "image", media={"kind": 1, "mime_type": "m"})]),
        _lib([_lib_entry("a", "image", media={"kind": "image", "mime_type": 1})]),
        _lib([_lib_entry("a", None, source_chat="x")]),
        _lib([_lib_entry("a", None, source_chat={"session_id": 1})]),
    ],
)
def test_parse_library_malformed(payload: object) -> None:
    with pytest.raises(MuseProblem) as exc:
        parse_library(payload, LibraryView.FILES)
    _assert_shape(exc, "/fs/library")


def test_parse_library_missing_key() -> None:
    entry = _lib_entry("a", None)
    del entry["name"]
    _lib_arg = _lib([entry])
    with pytest.raises(MuseProblem) as exc:
        parse_library(_lib_arg, LibraryView.FILES)
    _assert_shape(exc, "/fs/library")


def test_parse_library_error_shape_hides_server_text() -> None:
    payload = {"ok": False, "error": {"code": "boom", "message": "tok-123"}}
    with pytest.raises(MuseProblem) as exc:
        parse_library(payload, LibraryView.IMAGES)
    _assert_shape(exc, "/fs/library")
    assert "tok-123" not in exc.value.problem.detail


def test_parse_library_error_without_code_is_shape_error() -> None:
    with pytest.raises(MuseProblem) as exc:
        parse_library({"ok": False, "error": {}}, LibraryView.IMAGES)
    _assert_shape(exc, "/fs/library")


def test_parse_library_error_not_found() -> None:
    payload = {"ok": False, "error": {"code": "FS_NOT_FOUND", "message": "m"}}
    with pytest.raises(MuseProblem) as exc:
        parse_library(payload, LibraryView.IMAGES)
    assert _problem_type(exc) == "not-found"


# --- parse_listing ---------------------------------------------------------

_FOLDER = WorkspacePath.parse("docs")


def _listing(entries: list[Any], /) -> dict:
    return {"path": "docs", "entries": entries}


def _fs(name: str, type_: str = "file", /, **extra: object) -> dict:
    entry: dict = {
        "name": name,
        "type": type_,
        "size": 3,
        "modifiedAt": "2026-01-02T03:04:05Z",
        "read_only": False,
    }
    entry.update(extra)
    return entry


def test_parse_listing_maps_entries() -> None:
    (entry,) = parse_listing(_listing([_fs("a.txt", read_only=True)]), _FOLDER)
    assert entry.path == WorkspacePath.parse("docs/a.txt")
    assert entry.kind is EntryKind.FILE
    assert entry.size == 3
    assert entry.modified_at == datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert entry.read_only is True


def test_parse_listing_root_folder_and_offset_date() -> None:
    payload = _listing([_fs("a", modifiedAt="2026-01-02T03:04:05+02:00")])
    (entry,) = parse_listing(payload, WorkspacePath.ROOT)
    assert entry.path == WorkspacePath.parse("a")
    assert entry.modified_at is not None
    assert entry.modified_at.utcoffset() is not None


def test_parse_listing_optional_fields() -> None:
    raw = {"name": "x", "type": "weird"}
    (entry,) = parse_listing(_listing([raw]), _FOLDER)
    assert entry.kind is EntryKind.OTHER
    assert entry.size is None
    assert entry.modified_at is None
    assert entry.read_only is False


def test_parse_listing_unparseable_date_is_none() -> None:
    (entry,) = parse_listing(_listing([_fs("a", modifiedAt="yesterday")]), _FOLDER)
    assert entry.modified_at is None


def test_parse_listing_sorts_folders_first_then_casefolded_name() -> None:
    entries = [
        _fs("b.txt"),
        _fs("Zeta", "directory"),
        _fs("A.txt"),
        _fs("alpha", "dir"),
    ]
    names = [e.path.name for e in parse_listing(_listing(entries), _FOLDER)]
    assert names == ["alpha", "Zeta", "A.txt", "b.txt"]


def test_parse_listing_empty() -> None:
    assert parse_listing(_listing([]), _FOLDER) == ()


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"path": "docs"},
        {"entries": "x"},
        _listing(["x"]),
        _listing([_fs("a", name=None)]),
        _listing([{"name": "a"}]),
        _listing([_fs("a", type=3)]),
        _listing([_fs("a/b")]),
        _listing([_fs("..")]),
        _listing([_fs("")]),
        _listing([_fs("a", size="1")]),
        _listing([_fs("a", modifiedAt=5)]),
        _listing([_fs("a", read_only="no")]),
    ],
)
def test_parse_listing_malformed(payload: object) -> None:
    with pytest.raises(MuseProblem) as exc:
        parse_listing(payload, _FOLDER)
    _assert_shape(exc, "/fs/list")


# --- parse_stat ------------------------------------------------------------


def _stat(**extra: object) -> dict:
    result: dict = {
        "kind": "file",
        "path": "docs/a.txt",
        "size": 9,
        "modified_ms": 1_700_000_000_000,
        "read_only": True,
    }
    result.update(extra)
    return {"ok": True, "result": result}


def test_parse_stat_maps_entry() -> None:
    entry = parse_stat(_stat())
    assert entry.path == WorkspacePath.parse("docs/a.txt")
    assert entry.kind is EntryKind.FILE
    assert entry.size == 9
    assert entry.modified_at == datetime(2023, 11, 14, 22, 13, 20, tzinfo=UTC)
    assert entry.read_only is True


def test_parse_stat_directory() -> None:
    assert parse_stat(_stat(kind="directory")).kind is EntryKind.FOLDER


@pytest.mark.parametrize("code", ["FS_NOT_FOUND", "ENOENT", "No_Such_File"])
def test_parse_stat_not_found(code: str) -> None:
    payload = {"ok": False, "error": {"code": code, "message": "m"}}
    with pytest.raises(MuseProblem) as exc:
        parse_stat(payload)
    assert _problem_type(exc) == "not-found"


def test_parse_stat_other_error() -> None:
    payload = {"ok": False, "error": {"code": "denied", "message": "secret-msg"}}
    with pytest.raises(MuseProblem) as exc:
        parse_stat(payload)
    _assert_shape(exc, "/fs/stat")
    assert "secret-msg" not in exc.value.problem.detail


@pytest.mark.parametrize(
    "payload",
    [
        {"ok": True},
        _stat(kind=1),
        _stat(path="../x"),
        _stat(path=1),
        _stat(size="1"),
        _stat(modified_ms="1"),
        _stat(read_only=1),
        {"ok": False, "error": "x"},
    ],
)
def test_parse_stat_malformed(payload: object) -> None:
    with pytest.raises(MuseProblem) as exc:
        parse_stat(payload)
    _assert_shape(exc, "/fs/stat")


def test_parse_stat_out_of_range_time_is_protocol_changed() -> None:
    _stat_arg = _stat(modified_ms=10**20)
    with pytest.raises(MuseProblem) as exc:
        parse_stat(_stat_arg)
    _assert_shape(exc, "/fs/stat")


# --- parse_spaces ----------------------------------------------------------


def test_parse_spaces_maps_items() -> None:
    payload = {
        "spaces": [{"id": "s1", "title": "One"}, {"space_id": "s2", "name": "Two"}]
    }
    first, second = parse_spaces(payload)
    assert (first.id, first.title, first.view) == ("s1", "One", LibraryView.SPACES)
    assert (second.id, second.title) == ("s2", "Two")
    assert first.ref is None
    assert first.created_at is None


def test_parse_spaces_untitled_and_non_string_title() -> None:
    payload = {"spaces": [{"id": "s1"}, {"id": "s2", "title": 4}]}
    assert [s.title for s in parse_spaces(payload)] == [None, None]


def test_parse_spaces_empty() -> None:
    assert parse_spaces({"spaces": []}) == ()


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {},
        {"spaces": "x"},
        {"spaces": ["x"]},
        {"spaces": [{}]},
        {"spaces": [{"id": 1}]},
        {"spaces": [{"space_id": None}]},
    ],
)
def test_parse_spaces_malformed(payload: object) -> None:
    with pytest.raises(MuseProblem) as exc:
        parse_spaces(payload)
    _assert_shape(exc, "/spaces/v2")


# --- parse_read ------------------------------------------------------------


def _read(**extra: object) -> dict:
    result: dict = {
        "data_base64": base64.b64encode(b"hello").decode(),
        "text": "hello",
        "eof": True,
        "len": 5,
        "offset": 10,
    }
    result.update(extra)
    return {"ok": True, "result": result}


def test_parse_read_decodes_chunk() -> None:
    assert parse_read(_read()) == ReadChunk(data=b"hello", eof=True, offset=10)


@pytest.mark.parametrize(
    "payload",
    [
        {"ok": True},
        _read(data_base64="!!notbase64"),
        _read(data_base64=3),
        _read(eof="yes"),
        _read(offset="0"),
        {"ok": False, "error": {"code": "x"}},
    ],
)
def test_parse_read_malformed(payload: object) -> None:
    with pytest.raises(MuseProblem) as exc:
        parse_read(payload)
    _assert_shape(exc, "/fs/read")
