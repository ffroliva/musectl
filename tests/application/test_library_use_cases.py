import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from musectl.adapters.output import FolderOutput
from musectl.application.library import (
    LIST_MAX,
    MAX_DOWNLOAD_BYTES,
    MAX_PAGES,
    PAGE_SIZE,
    ListResult,
    SaveReport,
    list_items,
    resolve_items,
    save_items,
)
from musectl.domain.library import LibraryPage, LibraryView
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
    assert [i.title for i in found.items] == ["f0.mp4", "f1.mp4", "f2.mp4", "f3.mp4"]
    assert not found.truncated
    assert [c[3] for c in port.calls] == [0, PAGE_SIZE]
    assert port.sessions == 1


def test_list_stops_when_nothing_more() -> None:
    port = FakeLibrary(many(3))
    found = go(list_items(port, LibraryView.IMAGES, 20, MediaFilter.parse([], ["mp4"])))
    assert found == ListResult(items=(), truncated=False)
    assert len(port.calls) == 1


def test_list_without_a_match_stops_after_max_pages() -> None:
    port = FakeLibrary(many(PAGE_SIZE * 12))
    found = go(list_items(port, LibraryView.IMAGES, 5, MediaFilter.parse([], ["mp4"])))
    assert found == ListResult(items=(), truncated=True)
    assert len(port.calls) == MAX_PAGES
    assert port.sessions == 1


def test_offset_steps_by_returned_count_even_after_a_short_page() -> None:
    port = FakeLibrary(many(PAGE_SIZE * 3), short=3)
    go(list_items(port, LibraryView.IMAGES, 5, MediaFilter.parse([], ["mp4"])))
    assert [c[3] for c in port.calls] == list(range(0, PAGE_SIZE * 3, 3))[:MAX_PAGES]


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


def test_resolve_pages_by_returned_entry_count() -> None:
    port = FakeLibrary(many(120), short=50)
    found = go(resolve_items(port, LibraryView.IMAGES, ["workspace/m/f60.png"]))
    assert found[0].id == "workspace/m/f60.png"
    assert [c[3] for c in port.calls] == [0, 50]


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


def test_rerun_of_items_without_size_makes_no_request(tmp_path: Path) -> None:
    items = [item(f"workspace/m/{n}.png", size=None) for n in "abc"]
    out = FolderOutput(tmp_path, overwrite=False)
    first_port = FakeLibrary(items)
    assert len(go(save_items(first_port, items, out)).saved) == 3
    port = FakeLibrary(items)
    report = go(save_items(port, items, out))
    assert len(report.skipped) == 3
    assert port.calls == []
    assert port.sessions == 0


def test_overwrite_downloads_items_without_size_again(tmp_path: Path) -> None:
    items = [item("workspace/m/a.png", size=None)]
    out = FolderOutput(tmp_path, overwrite=True)
    taken = tmp_path / out.name_for("a.png", items[0].id, "png")
    taken.write_bytes(b"old")
    report = go(
        save_items(FakeLibrary(items, {"workspace/m/a.png": b"new"}), items, out)
    )
    assert report.saved == (taken,)
    assert taken.read_bytes() == b"new"


def test_list_resolve_and_save_share_the_callers_session(tmp_path: Path) -> None:
    port = FakeLibrary(many(PAGE_SIZE * 2 + 3))
    ids = ["workspace/m/f0.png", "workspace/m/f150.png", "workspace/m/f202.png"]

    async def run() -> None:
        async with port.session():
            await list_items(
                port, LibraryView.IMAGES, 5, MediaFilter.parse([], ["mp4"])
            )
            found = await resolve_items(port, LibraryView.IMAGES, ids)
            await save_items(port, found, FolderOutput(tmp_path, overwrite=False))

    go(run())
    assert port.sessions == 1
    assert sum(c[0] == "read_bytes" for c in port.calls) == 3


def test_resolve_pages_inside_one_session() -> None:
    port = FakeLibrary(many(PAGE_SIZE * 3))
    go(resolve_items(port, LibraryView.IMAGES, ["workspace/m/f250.png"]))
    assert len(port.calls) == 3
    assert port.sessions == 1


def test_overwrite_reports_an_identical_download_as_skipped(tmp_path: Path) -> None:
    items = many(1)
    out = FolderOutput(tmp_path, overwrite=True)
    same = tmp_path / out.name_for(items[0].title, items[0].id, "png")
    same.write_bytes(b"abc")
    port = FakeLibrary(items)
    report = go(save_items(port, items, out))
    assert report == SaveReport(saved=(), skipped=(same.name,))
    assert len(port.calls) == 1


def test_list_drops_repeated_ids_across_pages() -> None:
    page1_items = [
        item("workspace/m/f0.png"),
        item("workspace/m/f1.png"),
        item("workspace/m/f2.png", title="first-f2.png"),
    ]
    page2_items = [
        item("workspace/m/f2.png", title="later-f2.png"),
        item("workspace/m/f3.png"),
        item("workspace/m/f4.png"),
    ]

    class OverlappingLibrary(FakeLibrary):
        async def list_library(
            self, view: LibraryView, limit: int, offset: int
        ) -> LibraryPage:
            self.calls.append(("list_library", view, limit, offset))
            if offset == 0:
                return LibraryPage(
                    items=tuple(page1_items), has_more=True, total=6, raw_count=3
                )
            return LibraryPage(
                items=tuple(page2_items), has_more=False, total=6, raw_count=3
            )

    port = OverlappingLibrary()
    found = go(list_items(port, LibraryView.IMAGES, 4, ALL))
    assert [i.id for i in found.items] == [
        "workspace/m/f0.png",
        "workspace/m/f1.png",
        "workspace/m/f2.png",
        "workspace/m/f3.png",
    ]
    assert found.items[2].title == "first-f2.png"
    assert not found.truncated


def test_same_size_and_same_mtime_skips_without_a_request(tmp_path: Path) -> None:
    mtime = datetime(2026, 6, 1, 12, 0, 0, 123000, tzinfo=UTC)
    items = [item("workspace/m/doc.md", size=3, created_at=mtime)]
    out = FolderOutput(tmp_path, overwrite=False)
    first = go(
        save_items(FakeLibrary(items, {"workspace/m/doc.md": b"abc"}), items, out)
    )
    assert len(first.saved) == 1
    assert abs(first.saved[0].stat().st_mtime - mtime.timestamp()) < 0.001
    port = FakeLibrary(items, {"workspace/m/doc.md": b"abc"})
    second = go(save_items(port, items, out))
    assert second == SaveReport(saved=(), skipped=(first.saved[0].name,))
    assert port.calls == []
    assert port.sessions == 0


def test_same_size_and_different_mtime_downloads_again(tmp_path: Path) -> None:
    t1 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 6, 1, 12, 5, 0, tzinfo=UTC)
    initial = [item("workspace/m/doc.md", size=3, created_at=t1)]
    out = FolderOutput(tmp_path, overwrite=False)
    first = go(
        save_items(FakeLibrary(initial, {"workspace/m/doc.md": b"abc"}), initial, out)
    )
    assert len(first.saved) == 1

    touched = [item("workspace/m/doc.md", size=3, created_at=t2)]
    same_bytes_port = FakeLibrary(touched, {"workspace/m/doc.md": b"abc"})
    report = go(save_items(same_bytes_port, touched, out))
    assert report == SaveReport(saved=(), skipped=(first.saved[0].name,))
    assert len(same_bytes_port.calls) == 1

    edited_port = FakeLibrary(touched, {"workspace/m/doc.md": b"xyz"})
    pending = save_items(edited_port, touched, out)
    with pytest.raises(MuseProblem) as exc:
        go(pending)
    assert "--overwrite" in exc.value.problem.detail
    assert len(edited_port.calls) == 1
    assert first.saved[0].read_bytes() == b"abc"
