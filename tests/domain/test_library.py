from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from musectl.domain.library import (
    EntryKind,
    LibraryItem,
    LibraryView,
    WorkspaceEntry,
    WorkspaceFile,
    WorkspacePath,
    millis_to_datetime,
)
from musectl.domain.problem import MuseProblem


@pytest.mark.parametrize(
    ("raw", "sentinel"),
    [
        ("../x", "../x"),
        ("a/../b", "a/../b"),
        ("a\\..\\b", "..\\b"),
        ("./a", "./a"),
        (".", None),
        ("..", None),
        ("a\x00b", "\x00"),
        ("a\nb", "\n"),
        ("a\x7fb", "\x7f"),
        ("a\x85b", "\x85"),
        ("a?b", "a?b"),
        ("a#b", "a#b"),
        ("file:///etc/passwd", "etc/passwd"),
        ("http://example.com/a", "example.com"),
        ("C:\\x", "C:"),
        ("", None),
        ("/", None),
        ("///", None),
        ("/".join(["a" * 200] * 5 + ["a" * 20]), "a" * 200),
        ("a" * 256, "a" * 256),
        ("é" * 128, "é" * 10),
    ],
)
def test_workspace_path_refuses(raw: str, sentinel: str | None) -> None:
    with pytest.raises(MuseProblem) as exc_info:
        WorkspacePath.parse(raw)
    problem = exc_info.value.problem
    assert problem.type.endswith("#invalid-input")
    assert problem.detail
    if sentinel is not None:
        assert sentinel not in problem.detail


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/a//b", "a/b"),
        ("a\\b", "a/b"),
        ("a/b/", "a/b"),
        ("///a\\\\b///", "a/b"),
        ("file.png", "file.png"),
        (
            "/".join(["a" * 200] * 5 + ["a" * 19]),
            "/".join(["a" * 200] * 5 + ["a" * 19]),
        ),
        ("a" * 255, "a" * 255),
    ],
)
def test_workspace_path_normalises(raw: str, expected: str) -> None:
    parsed = WorkspacePath.parse(raw)
    assert parsed.text == expected


def test_url_path_encodes_spaces_and_unicode() -> None:
    with pytest.raises(MuseProblem) as exc_info:
        WorkspacePath.parse("my dir/é#.png")
    assert exc_info.value.problem.type.endswith("#invalid-input")
    assert "my dir" not in exc_info.value.problem.detail

    path = WorkspacePath.parse("my dir/é.png")
    assert path.url_path() == "my%20dir/%C3%A9.png"
    assert WorkspacePath.ROOT.url_path() == ""


def test_workspace_path_parent_child_and_name() -> None:
    assert WorkspacePath.ROOT.text == ""
    assert WorkspacePath.ROOT.name == ""
    with pytest.raises(ValueError, match="ROOT"):
        _ = WorkspacePath.ROOT.parent

    top = WorkspacePath.ROOT.child("clips")
    assert top == WorkspacePath.parse("clips")
    assert top.name == "clips"
    assert top.parent == WorkspacePath.ROOT

    nested = top.child("take 1.mp4")
    assert nested == WorkspacePath.parse("clips/take 1.mp4")
    assert nested.name == "take 1.mp4"
    assert nested.parent == top


@pytest.mark.parametrize(
    "bad_segment",
    [
        "",
        "a/b",
        "a\\b",
        "/a",
        "a/",
        ".",
        "..",
        "a\x00b",
        "a?b",
        "a#b",
        "a" * 256,
    ],
)
def test_workspace_path_child_refuses_invalid_segment(bad_segment: str) -> None:
    base = WorkspacePath.parse("dir")
    with pytest.raises(MuseProblem) as exc_info:
        base.child(bad_segment)
    assert exc_info.value.problem.type.endswith("#invalid-input")


def test_workspace_path_child_enforces_root_scheme_and_total_length() -> None:
    with pytest.raises(MuseProblem) as exc_info:
        WorkspacePath.ROOT.child("C:")
    assert exc_info.value.problem.type.endswith("#invalid-input")

    long_parent = WorkspacePath.parse("/".join(["a" * 200] * 5))
    with pytest.raises(MuseProblem) as exc_info:
        long_parent.child("b" * 25)
    assert exc_info.value.problem.type.endswith("#invalid-input")


def test_library_view_values() -> None:
    assert [v.value for v in LibraryView] == [
        "images",
        "videos",
        "audio",
        "documents",
        "spaces",
        "podcasts",
        "files",
    ]


@pytest.mark.parametrize(
    ("wire", "expected"),
    [
        ("file", EntryKind.FILE),
        ("FILE", EntryKind.FILE),
        ("dir", EntryKind.FOLDER),
        ("directory", EntryKind.FOLDER),
        ("folder", EntryKind.FOLDER),
        ("Directory", EntryKind.FOLDER),
        ("symlink", EntryKind.OTHER),
        ("", EntryKind.OTHER),
        ("unknown", EntryKind.OTHER),
    ],
)
def test_entry_kind_from_wire(wire: str, expected: EntryKind) -> None:
    assert EntryKind.from_wire(wire) is expected


def test_workspace_entry_and_library_item_immutability_and_defaults() -> None:
    path = WorkspacePath.parse("renders/hero.png")
    ts = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    entry = WorkspaceEntry(path=path, kind=EntryKind.FILE, size=1024, modified_at=ts)
    assert entry.read_only is False

    item = LibraryItem(
        id="item-1",
        view=LibraryView.IMAGES,
        title="Hero",
        created_at=ts,
        size=1024,
        mime_type="image/png",
        ref=WorkspaceFile(path=path),
    )
    assert item.conversation_id is None

    for obj, field in ((path, "text"), (entry, "size"), (item, "title")):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, "changed")


def test_millis_to_datetime_out_of_range_raises_value_error() -> None:
    for ms in (10**20, 10**15):
        with pytest.raises(ValueError):
            millis_to_datetime(ms)


def test_millis_to_datetime() -> None:
    assert millis_to_datetime(None) is None
    assert millis_to_datetime(-1) is None
    assert millis_to_datetime(-1_000_000) is None
    assert millis_to_datetime(0) == datetime(1970, 1, 1, 0, 0, tzinfo=UTC)
    assert millis_to_datetime(1_700_000_000_123) == datetime(
        2023, 11, 14, 22, 13, 20, 123000, tzinfo=UTC
    )
