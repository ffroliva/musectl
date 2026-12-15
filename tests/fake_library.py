"""In-memory stand-in for the library port."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

from musectl.domain.library import (
    LibraryItem,
    LibraryPage,
    LibraryView,
    MediaRef,
    WorkspaceEntry,
    WorkspaceFile,
    WorkspacePath,
)


def item(
    path: str,
    title: str | None = None,
    size: int | None = 3,
    created_at: datetime | None = None,
    view: LibraryView = LibraryView.IMAGES,
    mime_type: str | None = None,
) -> LibraryItem:
    return LibraryItem(
        id=path,
        view=view,
        title=title if title is not None else path.rsplit("/", 1)[-1],
        created_at=created_at,
        size=size,
        mime_type=mime_type,
        ref=WorkspaceFile(WorkspacePath.parse(path)),
    )


class FakeLibrary:
    """Serves ``items`` in pages of the requested size; records every call."""

    def __init__(
        self,
        items: list[LibraryItem] | None = None,
        data: dict[str, bytes] | None = None,
        fail_on: str | None = None,
        short: int | None = None,
    ) -> None:
        self.items = items or []
        self.data = data or {}
        self.fail_on = fail_on
        self.short = (
            short  # serve only this many items per page, as a filtered page does
        )
        self.calls: list[tuple[object, ...]] = []
        self.sessions = 0  # connections opened: nested sessions reuse the open one
        self.depth = 0

    async def list_library(
        self, view: LibraryView, limit: int, offset: int
    ) -> LibraryPage:
        self.calls.append(("list_library", view, limit, offset))
        chunk = self.items[offset : offset + limit]
        return LibraryPage(
            items=tuple(chunk[: self.short]),
            has_more=offset + limit < len(self.items),
            total=len(self.items),
            raw_count=len(chunk[: self.short]),
        )

    async def list_folder(self, path: WorkspacePath) -> tuple[WorkspaceEntry, ...]:
        self.calls.append(("list_folder", path))
        from musectl.domain.library import EntryKind

        prefix = f"{path.text}/" if path.text else ""
        children: dict[str, WorkspaceEntry] = {}
        for item in self.items:
            if not item.id.startswith(prefix):
                continue
            tail = item.id.removeprefix(prefix)
            name, separator, _ = tail.partition("/")
            child_path = path.child(name)
            children[name] = WorkspaceEntry(
                child_path,
                EntryKind.FOLDER if separator else EntryKind.FILE,
                None if separator else item.size,
                item.created_at,
            )
        return tuple(children.values())

    async def stat(self, path: WorkspacePath) -> WorkspaceEntry:
        from musectl.domain.library import EntryKind

        item = next((item for item in self.items if item.id == path.text), None)
        if item is None:
            raise FileNotFoundError(path.text)
        return WorkspaceEntry(path, EntryKind.FILE, item.size, item.created_at)

    async def read_bytes(self, ref: MediaRef, max_bytes: int) -> bytes:
        assert isinstance(ref, WorkspaceFile)
        self.calls.append(("read_bytes", ref.path.text, self.depth > 0))
        if ref.path.text == self.fail_on:
            raise OSError("transport failed")
        return self.data.get(ref.path.text, b"abc")

    @asynccontextmanager
    async def session(self) -> AsyncIterator[None]:
        self.sessions += self.depth == 0
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1
