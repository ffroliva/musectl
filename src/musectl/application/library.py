"""List, resolve and save items of a Muse library view."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from musectl.application.ports import FileConflict, FolderPort, LibraryPort
from musectl.domain.library import LibraryItem, LibraryPage, LibraryView, MediaRef
from musectl.domain.media_filter import (
    AUDIO,
    IMAGE,
    MEDIA_TYPES,
    VIDEO,
    MediaFilter,
    extension_of,
    media_type,
)
from musectl.domain.problem import invalid_input, not_found

LIST_MAX = 200
PAGE_SIZE = 100
MAX_PAGES = 10
# shortcut: whole file in memory; upgrade to ranged reads when a real file exceeds it.
MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024
_VIEW_KIND: dict[LibraryView, str] = {
    LibraryView.IMAGES: IMAGE,
    LibraryView.VIDEOS: VIDEO,
    LibraryView.AUDIO: AUDIO,
    LibraryView.PODCASTS: AUDIO,
}


@dataclass(frozen=True)
class ListResult:
    """Matching items; ``truncated`` when the page cap stopped the search early."""

    items: tuple[LibraryItem, ...]
    truncated: bool


@dataclass(frozen=True)
class SaveReport:
    """Outcome of saving library items into a folder.

    ``saved`` holds paths written in this run, ``skipped`` holds file names that
    already held the item, and ``conflicts`` holds file names that exist with
    other content and were left untouched. A non-empty ``conflicts`` tuple means
    those files were not replaced; pass ``--overwrite`` to replace them.
    """

    saved: tuple[Path, ...]
    skipped: tuple[str, ...]
    conflicts: tuple[str, ...] = ()
    media: tuple[dict[str, object], ...] = ()
    unknown: int | None = 0
    truncated: bool = False
    failed: tuple[dict[str, str], ...] = ()
    # A rate limit ended the run; ``remaining`` names the items not tried.
    stopped: bool = False
    remaining: tuple[str, ...] = ()


async def _pages(
    port: LibraryPort, view: LibraryView, max_pages: int
) -> AsyncIterator[LibraryPage]:
    offset = 0
    for _ in range(max_pages):
        page = await port.list_library(view, PAGE_SIZE, offset)
        yield page
        offset += page.raw_count
        if not page.has_more or page.raw_count == 0 or offset >= page.total:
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
    kind = _VIEW_KIND.get(view)
    async with port.session():
        async for page in _pages(port, view, MAX_PAGES):
            for item in page.items:
                if item.id not in found and ext_filter.matches(
                    _name(item), kind, item.mime_type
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

    Each item's file reference, size limit and target path are checked before
    anything is sent. Without ``--overwrite``, media items (image, video, audio)
    skip the download when an existing file has the same size (or the item's
    size is unknown), and a known different size is recorded in ``conflicts``.
    Document items are always downloaded and compared byte for byte: identical
    bytes are recorded in ``skipped``, while differing bytes without
    ``--overwrite`` are recorded in ``conflicts`` and the remaining items still
    run. ``--overwrite`` replaces differing files.
    """
    out.check()
    todo, skipped, conflicts = _plan(items, out)
    return await save_named_items(port, todo, out, skipped, conflicts)


async def save_named_items(
    port: LibraryPort,
    todo: dict[str, MediaRef],
    out: FolderPort,
    skipped: list[str] | None = None,
    conflicts: list[str] | None = None,
) -> SaveReport:
    """Write a preflighted name-to-reference plan over one library session."""
    saved: list[Path] = []
    skipped = [] if skipped is None else skipped
    conflicts = [] if conflicts is None else conflicts
    if todo:
        async with port.session():
            for name, ref in todo.items():
                data = await port.read_bytes(ref, MAX_DOWNLOAD_BYTES)
                try:
                    path = out.write_named(name, data)
                except FileConflict:
                    conflicts.append(name)
                    continue
                if path is None:
                    skipped.append(name)
                else:
                    saved.append(path)
    return SaveReport(tuple(saved), tuple(skipped), tuple(conflicts))


def _plan(
    items: Sequence[LibraryItem], out: FolderPort
) -> tuple[dict[str, MediaRef], list[str], list[str]]:
    todo: dict[str, MediaRef] = {}
    skipped: list[str] = []
    conflicts: list[str] = []
    for item in items:
        if item.ref is None:
            raise invalid_input(f"{item.view.value} item {item.id!r} has no file")
        if item.size is not None and item.size > MAX_DOWNLOAD_BYTES:
            raise invalid_input(
                f"{item.id!r} is {item.size} bytes; downloads are limited to "
                f"{MAX_DOWNLOAD_BYTES} bytes"
            )
        name = out.name_for(item.title, item.id, extension_of(_name(item)))
        try:
            already_saved = out.check_name(
                name, item.size, skip_by_size=_is_media(item)
            )
        except FileConflict:
            conflicts.append(name)
            continue
        if already_saved:
            skipped.append(name)
        else:
            todo[name] = item.ref
    return todo, skipped, conflicts


def _is_media(item: LibraryItem) -> bool:
    return (
        media_type(_name(item), _VIEW_KIND.get(item.view), item.mime_type)
        in MEDIA_TYPES
    )


def _name(item: LibraryItem) -> str:
    return item.title or item.id
