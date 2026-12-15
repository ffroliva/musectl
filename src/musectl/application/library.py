"""List, resolve and save items of a Muse library view."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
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
    """Files written, and names skipped because an identical file was there."""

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
    found: list[LibraryItem] = []
    more = False
    async with port.session():
        async for page in _pages(port, view, MAX_PAGES):
            found += [
                i for i in page.items if ext_filter.matches(_name(i), None, i.mime_type)
            ]
            more = page.has_more
            if len(found) >= limit:
                break
    return ListResult(tuple(found[:limit]), truncated=more and len(found) < limit)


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
    ``--overwrite``, a file of the same name and size counts as already saved
    and costs no request, and so does one of unknown size, because the name
    carries a digest of the item id; ``--overwrite`` downloads it again.
    """
    out.check()
    todo, skipped = _plan(items, out)
    saved: list[Path] = []
    if todo:
        async with port.session():
            for name, ref in todo.items():
                path = out.write_named(
                    name, await port.read_bytes(ref, MAX_DOWNLOAD_BYTES)
                )
                if path is None:
                    skipped.append(name)
                else:
                    saved.append(path)
    return SaveReport(tuple(saved), tuple(skipped))


def _plan(
    items: Sequence[LibraryItem], out: FolderPort
) -> tuple[dict[str, MediaRef], list[str]]:
    todo: dict[str, MediaRef] = {}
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
        if out.check_name(name, item.size):
            skipped.append(name)
        else:
            todo[name] = item.ref
    return todo, skipped


def _name(item: LibraryItem) -> str:
    return item.title or item.id
