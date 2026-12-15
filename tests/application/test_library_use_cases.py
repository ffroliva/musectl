import asyncio
from pathlib import Path

import pytest

from musectl.adapters.output import FolderOutput
from musectl.application.library import (
    LIST_MAX,
    MAX_DOWNLOAD_BYTES,
    MAX_PAGES,
    PAGE_SIZE,
    list_items,
    resolve_items,
    save_items,
)
from musectl.domain.library import LibraryView
from musectl.domain.media_filter import MediaFilter
from musectl.domain.problem import MuseProblem
from tests.fake_library import FakeLibrary, item

ALL = MediaFilter.parse([], [])


def go(coro):
    return asyncio.run(coro)


def many(count: int, ext: str = "png") -> list:
    return [item(f"workspace/m/f{i}.{ext}") for i in range(count)]


def test_list_pages_until_limit_matches() -> None:
    port = FakeLibrary(many(PAGE_SIZE) + many(5, "mp4") + many(3, "jpg"))
    port.items[-3:] = [item(f"workspace/n/g{i}.mp4") for i in range(3)]
    found = go(list_items(port, LibraryView.IMAGES, 4, MediaFilter.parse([], ["mp4"])))
    assert [i.title for i in found] == ["f0.mp4", "f1.mp4", "f2.mp4", "f3.mp4"]
    assert [c[3] for c in port.calls] == [0, PAGE_SIZE]


def test_list_stops_when_nothing_more() -> None:
    port = FakeLibrary(many(3))
    assert (
        go(list_items(port, LibraryView.IMAGES, 20, MediaFilter.parse([], ["mp4"])))
        == []
    )
    assert len(port.calls) == 1


def test_list_without_a_match_stops_after_max_pages() -> None:
    port = FakeLibrary(many(PAGE_SIZE * 12))
    found = go(list_items(port, LibraryView.IMAGES, 5, MediaFilter.parse([], ["mp4"])))
    assert found == []
    assert len(port.calls) == MAX_PAGES


def test_offset_steps_by_page_size_even_after_a_short_page() -> None:
    port = FakeLibrary(many(PAGE_SIZE * 3), short=3)
    go(list_items(port, LibraryView.IMAGES, 5, MediaFilter.parse([], ["mp4"])))
    assert [c[3] for c in port.calls] == [0, PAGE_SIZE, 2 * PAGE_SIZE]


@pytest.mark.parametrize("limit", [0, LIST_MAX + 1])
def test_list_refuses_a_bad_limit_before_the_port(limit: int) -> None:
    port = FakeLibrary(many(3))
    pending = list_items(port, LibraryView.IMAGES, limit, ALL)
    with pytest.raises(MuseProblem) as exc:
        go(pending)
    assert exc.value.problem.exit_code == 2
    assert port.calls == []


def test_resolve_returns_items_in_requested_order() -> None:
    port = FakeLibrary(many(PAGE_SIZE + 2))
    ids = ["workspace/m/f101.png", "workspace/m/f0.png", "workspace/m/f0.png"]
    found = go(resolve_items(port, LibraryView.IMAGES, ids))
    assert [i.id for i in found] == ["workspace/m/f101.png", "workspace/m/f0.png"]


def test_resolve_unknown_id_is_not_found_within_max_pages() -> None:
    port = FakeLibrary(many(PAGE_SIZE * 3))
    pending = resolve_items(port, LibraryView.IMAGES, ["nope\x1b[31m"], max_pages=2)
    with pytest.raises(MuseProblem) as exc:
        go(pending)
    assert exc.value.problem.type.endswith("#not-found")
    assert "\x1b" not in exc.value.problem.detail
    assert len(port.calls) == 2


def test_unwritable_folder_fails_before_the_port(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    port = FakeLibrary(many(1))
    pending = save_items(port, port.items, FolderOutput(blocker, overwrite=False))
    with pytest.raises(MuseProblem) as exc:
        go(pending)
    assert exc.value.problem.exit_code == 2
    assert port.calls == []
    assert port.sessions == 0


def test_save_runs_in_one_session_and_skips_identical(tmp_path: Path) -> None:
    items = many(3)
    port = FakeLibrary(items)
    out = FolderOutput(tmp_path, overwrite=False)
    first = go(save_items(port, items, out))
    assert len(first.saved) == 3
    assert first.skipped == ()
    assert port.sessions == 1
    assert all(c[2] for c in port.calls)
    port.calls.clear()
    second = go(save_items(port, items, out))
    assert second.saved == ()
    assert len(second.skipped) == 3
    assert port.calls == []
    assert port.sessions == 1


def test_same_title_items_both_saved(tmp_path: Path) -> None:
    items = [
        item("workspace/a/image.png", "image.png"),
        item("workspace/b/image.png", "image.png"),
    ]
    port = FakeLibrary(
        items, {"workspace/a/image.png": b"one", "workspace/b/image.png": b"two"}
    )
    report = go(save_items(port, items, FolderOutput(tmp_path, overwrite=False)))
    assert len(set(report.saved)) == 2
    assert sorted(p.read_bytes() for p in report.saved) == [b"one", b"two"]


def test_existing_different_file_refused_before_any_download(tmp_path: Path) -> None:
    items = many(2)
    out = FolderOutput(tmp_path, overwrite=False)
    taken = tmp_path / out.name_for(items[1].title, items[1].id, "png")
    taken.write_bytes(b"different size")
    port = FakeLibrary(items)
    pending = save_items(port, items, out)
    with pytest.raises(MuseProblem) as exc:
        go(pending)
    assert exc.value.problem.exit_code == 2
    assert port.calls == []
    assert taken.read_bytes() == b"different size"


def test_overwrite_replaces_a_different_file(tmp_path: Path) -> None:
    items = many(1)
    out = FolderOutput(tmp_path, overwrite=True)
    taken = tmp_path / out.name_for(items[0].title, items[0].id, "png")
    taken.write_bytes(b"different size")
    report = go(save_items(FakeLibrary(items), items, out))
    assert report.saved == (taken,)
    assert taken.read_bytes() == b"abc"


def test_failure_mid_download_keeps_saved_files(tmp_path: Path) -> None:
    items = many(3)
    port = FakeLibrary(items, fail_on=items[1].id)
    pending = save_items(port, items, FolderOutput(tmp_path, overwrite=False))
    with pytest.raises(OSError, match="transport"):
        go(pending)
    files = sorted(p.name for p in tmp_path.iterdir())
    assert len(files) == 1
    assert not any(n.endswith(".part") for n in files)


def test_item_without_a_file_is_refused_before_the_port(tmp_path: Path) -> None:
    from dataclasses import replace

    items = [replace(many(1)[0], ref=None)]
    port = FakeLibrary(items)
    pending = save_items(port, items, FolderOutput(tmp_path, overwrite=False))
    with pytest.raises(MuseProblem):
        go(pending)
    assert port.sessions == 0


def test_item_over_the_download_limit_is_refused_before_the_port(
    tmp_path: Path,
) -> None:
    items = [item("workspace/m/big.mp4", size=MAX_DOWNLOAD_BYTES + 1)]
    port = FakeLibrary(items)
    pending = save_items(port, items, FolderOutput(tmp_path, overwrite=False))
    with pytest.raises(MuseProblem) as exc:
        go(pending)
    assert exc.value.problem.exit_code == 2
    assert port.calls == []


def test_same_name_and_size_counts_as_saved_without_a_request(tmp_path: Path) -> None:
    items = many(1)
    out = FolderOutput(tmp_path, overwrite=False)
    taken = tmp_path / out.name_for(items[0].title, items[0].id, "png")
    taken.write_bytes(b"xyz")
    port = FakeLibrary(items)
    report = go(save_items(port, items, out))
    assert report.skipped == (taken.name,)
    assert port.calls == []
    assert port.sessions == 0
    assert taken.read_bytes() == b"xyz"


def test_overwrite_never_skips_a_same_size_different_file(tmp_path: Path) -> None:
    items = many(1)
    out = FolderOutput(tmp_path, overwrite=True)
    taken = tmp_path / out.name_for(items[0].title, items[0].id, "png")
    taken.write_bytes(b"xyz")
    report = go(save_items(FakeLibrary(items), items, out))
    assert report.saved == (taken,)
    assert taken.read_bytes() == b"abc"


def test_unknown_size_compares_bytes_after_download(tmp_path: Path) -> None:
    items = [item("workspace/m/a.png", size=None), item("workspace/m/b.png", size=None)]
    out = FolderOutput(tmp_path, overwrite=False)
    same = tmp_path / out.name_for("a.png", items[0].id, "png")
    same.write_bytes(b"abc")
    report = go(save_items(FakeLibrary(items[:1]), items[:1], out))
    assert report.skipped == (same.name,)
    other = tmp_path / out.name_for("b.png", items[1].id, "png")
    other.write_bytes(b"other content")
    pending = save_items(FakeLibrary(items[1:]), items[1:], out)
    with pytest.raises(MuseProblem):
        go(pending)
    assert other.read_bytes() == b"other content"
