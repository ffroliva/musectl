"""List, resolve and save items of a Muse library view."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from musectl.application.ports import FolderPort, LibraryPort
from musectl.domain.library import LibraryItem, LibraryPage, LibraryView, MediaRef
from musectl.domain.media_filter import MediaFilter, extension_of
from musectl.domain.problem import invalid_input, not_found

LIST_MAX = 200
PAGE_SIZE = 100
MAX_PAGES = 10
# shortcut: whole file in memory; upgrade to ranged reads when a real file exceeds it.
MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024


@dataclass(frozen=True)
class ListResult:
    """Matching items; ``truncated`` when the page cap stopped the search early."""

    items: tuple[LibraryItem, ...]
    truncated: bool


@dataclass(frozen=True)
class SaveReport:
    """Files written, and names skipped without replacing an existing file.

    Without ``--overwrite``, a name is skipped before any request when an
    existing file matches the item's size (or the item has no size) and its
    server modification time (or the item has none). A name that is downloaded
    -- because ``--overwrite`` is set, the modification time differs, or a file
    appeared meanwhile -- is also skipped when the existing file holds the
    exact downloaded bytes.
    """

    saved: tuple[Path, ...]
    skipped: tuple[str, ...]


async def _pages(
    port: LibraryPort, view: LibraryView, max_pages: int
) -> AsyncIterator[LibraryPage]:
    offset = 0
    for _ in range(max_pages):
        page = await port.list_library(view, PAGE_SIZE, offset)
        yield page
        offset += page.raw_count
        if page.has_more and page.raw_count == 0:
            return
        if not page.has_more or offset >= page.total:
            return


async def list_items(
    port: LibraryPort, view: LibraryView, limit: int, ext_filter: MediaFilter
) -> ListResult:
    """The first ``limit`` items of ``view`` that pass ``ext_filter``.

    At most ``MAX_PAGES`` pages are read, inside one session; ``truncated``
    says that fewer than ``limit`` matched and more entries remain unread.
    """
    if not 1 <= limit <= LIST_MAX:
        raise invalid_input(f"--limit must be between 1 and {LIST_MAX}")
    found: dict[str, LibraryItem] = {}
    more = False
    async with port.session():
        async for page in _pages(port, view, MAX_PAGES):
            for item in page.items:
                if item.id not in found and ext_filter.matches(
                    _name(item), None, item.mime_type
                ):
                    found[item.id] = item
            more = page.has_more
            if len(found) >= limit:
                break
    return ListResult(
        tuple(found.values())[:limit], truncated=more and len(found) < limit
    )


async def resolve_items(
    port: LibraryPort, view: LibraryView, ids: Sequence[str], max_pages: int = MAX_PAGES
) -> list[LibraryItem]:
    """The items of ``view`` with ``ids``, in that order, duplicates once."""
    wanted = dict.fromkeys(ids)
    found: dict[str, LibraryItem] = {}
    async with port.session():
        async for page in _pages(port, view, max_pages):
            found.update((i.id, i) for i in page.items if i.id in wanted)
            if len(found) == len(wanted):
                break
    missing = [i for i in wanted if i not in found]
    if missing:
        raise not_found(
            f"{len(missing)} item(s) not in the first {max_pages * PAGE_SIZE} "
            f"entries of {view.value}, starting with {missing[0]!r}"
        )
    return [found[i] for i in wanted]


async def save_items(
    port: LibraryPort, items: Sequence[LibraryItem], out: FolderPort
) -> SaveReport:
    """Download ``items`` one after another into ``out`` over one connection.

    Every item and name is checked before anything is sent. Without
    ``--overwrite``, an existing file skips the download when its size matches
    (or the item's size is unknown) and its modification time matches the
    item's server modification time (or the item carries none). When the
    modification time differs, the item is downloaded and compared by bytes;
    ``--overwrite`` always downloads it again.
    """
    out.check()
    todo, skipped = _plan(items, out)
    saved: list[Path] = []
    if todo:
        async with port.session():
            for name, (ref, modified_at) in todo.items():
                path = out.write_named(
                    name,
                    await port.read_bytes(ref, MAX_DOWNLOAD_BYTES),
                    modified_at,
                )
                if path is None:
                    skipped.append(name)
                else:
                    saved.append(path)
    return SaveReport(tuple(saved), tuple(skipped))


def _plan(
    items: Sequence[LibraryItem], out: FolderPort
) -> tuple[dict[str, tuple[MediaRef, datetime | None]], list[str]]:
    todo: dict[str, tuple[MediaRef, datetime | None]] = {}
    skipped: list[str] = []
    for item in items:
        if item.ref is None:
            raise invalid_input(f"{item.view.value} item {item.id!r} has no file")
        if item.size is not None and item.size > MAX_DOWNLOAD_BYTES:
            raise invalid_input(
                f"{item.id!r} is {item.size} bytes; downloads are limited to "
                f"{MAX_DOWNLOAD_BYTES} bytes"
            )
        name = out.name_for(item.title, item.id, extension_of(_name(item)))
        if out.check_name(name, item.size, item.created_at):
            skipped.append(name)
        else:
            todo[name] = (item.ref, item.created_at)
    return todo, skipped


def _name(item: LibraryItem) -> str:
    return item.title or item.id
