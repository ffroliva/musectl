"""List and save media linked in a conversation transcript."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import cast

from musectl.application.conversations import (
    _OUTAGE_STREAK,
    SHOW_MAX,
    _is,
    cached_transcript,
    show_transcript,
)
from musectl.application.library import MAX_DOWNLOAD_BYTES, SaveReport
from musectl.application.ports import (
    CachePort,
    ConversationPort,
    FileConflict,
    FolderPort,
    LibraryPort,
)
from musectl.domain.conversation import ConversationId, MediaLink, Message, Transcript
from musectl.domain.library import MediaRef, WorkspaceFile, WorkspacePath
from musectl.domain.media_filter import MediaFilter, extension_of
from musectl.domain.problem import (
    PROBLEM_BASE,
    MuseProblem,
    RequestFailed,
    capture_failed,
    invalid_input,
    network,
    not_found,
    not_logged_in,
    rate_limited,
)

# Failures that belong to one media item, so a download records them and goes on.
# protocol-changed is left out: a broken connection raises it too, and that ends the run.
_ITEM_FAILURES = (not_found, invalid_input, capture_failed)


@dataclass(frozen=True)
class MediaSelection:
    items: list[tuple[Message, MediaLink, WorkspaceFile]]
    unknown: int


def media_refs(
    transcript: Transcript, filters: MediaFilter, since: datetime | None
) -> MediaSelection:
    selected = []
    unknown = 0
    for message in transcript.messages:
        if since and (message.created_at is None or message.created_at < since):
            continue
        unknown += message.unknown_media
        found, invalid = _message_media(message, filters)
        selected.extend(found)
        unknown += invalid
    return MediaSelection(selected, unknown)


def _message_media(
    message: Message, filters: MediaFilter
) -> tuple[list[tuple[Message, MediaLink, WorkspaceFile]], int]:
    selected = []
    unknown = 0
    for link in message.media:
        name = link.source.rsplit("/", 1)[-1]
        if not link.source.startswith("workspace/"):
            unknown += 1
            continue
        try:
            ref = WorkspaceFile(WorkspacePath.parse(link.source))
        except MuseProblem:
            unknown += 1
            continue
        if filters.matches(name, link.kind, None):
            selected.append((message, link, ref))
    return selected, unknown


async def save_chat_media(
    conversations: ConversationPort | None,
    library: LibraryPort | None,
    cache: CachePort | None,
    chat: str | None,
    filters: MediaFilter,
    since: datetime | None,
    out: FolderPort | None,
    list_only: bool,
    cached: bool,
) -> SaveReport:
    conversation = None if chat in (None, "main") else ConversationId.parse(chat)
    if not list_only and not cached:
        cast(FolderPort, out).check()
    if cached:
        transcript = cached_transcript(
            cast(CachePort, cache), conversation, SHOW_MAX
        ).transcript
    else:
        if list_only:
            shown = await show_transcript(
                cast(ConversationPort, conversations), cache, conversation, SHOW_MAX
            )
            transcript = shown.transcript
        else:
            async with cast(LibraryPort, library).session():
                shown = await show_transcript(
                    cast(ConversationPort, conversations), cache, conversation, SHOW_MAX
                )
                transcript = shown.transcript
                return await _save_selection(
                    transcript,
                    filters,
                    since,
                    cast(LibraryPort, library),
                    cast(FolderPort, out),
                )
    return _list_selection(transcript, filters, since, cached)


async def _save_selection(
    transcript: Transcript,
    filters: MediaFilter,
    since: datetime | None,
    library: LibraryPort,
    out: FolderPort,
) -> SaveReport:
    selection = media_refs(transcript, filters, since)
    details = _media_details(selection)
    run = await _save_media(selection, library, out)
    return SaveReport(
        saved=tuple(run.saved),
        skipped=tuple(run.skipped),
        conflicts=tuple(run.conflicts),
        media=details,
        unknown=selection.unknown,
        truncated=_transcript_truncated(transcript),
        failed=tuple(run.failed),
        stopped=run.remaining is not None,
        remaining=run.remaining or (),
    )


def _list_selection(
    transcript: Transcript, filters: MediaFilter, since: datetime | None, cached: bool
) -> SaveReport:
    selection = media_refs(transcript, filters, since)
    details = _media_details(selection)
    return SaveReport(
        saved=(),
        skipped=(),
        media=details,
        unknown=None if cached else selection.unknown,
        truncated=_transcript_truncated(transcript),
    )


def _media_details(selection: MediaSelection) -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "message_id": message.id,
            "kind": link.kind,
            "name": ref.path.name,
            "created_at": message.created_at.isoformat()
            if message.created_at
            else None,
        }
        for message, link, ref in selection.items
    )


@dataclass
class _MediaRun:
    """What one media download did, filled in as it goes."""

    saved: list[Path] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)
    # The items a rate limit left untried; None when the run was not stopped.
    remaining: tuple[str, ...] | None = None


async def _save_media(
    selection: MediaSelection, library: LibraryPort, out: FolderPort
) -> _MediaRun:
    run = _MediaRun()
    todo = _media_to_read(selection, out, run)
    names = list(todo)
    network_streak = 0
    for index, (name, ref) in enumerate(todo.items()):
        data, stop, network_streak = await _read_media(
            name, ref, library, run.failed, network_streak
        )
        if stop:
            run.remaining = tuple(names[index:])
            break
        if data is not None:
            _write_media(name, data, out, run)
    return run


def _media_to_read(
    selection: MediaSelection, out: FolderPort, run: _MediaRun
) -> dict[str, MediaRef]:
    """The items still to download, by file name; the others go into ``run``."""
    todo: dict[str, MediaRef] = {}
    for message, link, ref in selection.items:
        name = out.name_for(
            ref.path.name, f"{message.id}/{link.source}", extension_of(ref.path.name)
        )
        try:
            if out.check_name(name, None):
                run.skipped.append(name)
                continue
        except FileConflict:
            run.conflicts.append(name)
            continue
        if link.missing:
            run.failed.append({"name": name, "type": PROBLEM_BASE + not_found.slug})
            continue
        todo[name] = ref
    return todo


def _write_media(name: str, data: bytes, out: FolderPort, run: _MediaRun) -> None:
    try:
        path = out.write_named(name, data)
    except FileConflict:
        run.conflicts.append(name)
        return
    if path is None:
        run.skipped.append(name)
    else:
        run.saved.append(path)


async def _read_media(
    name: str,
    ref: MediaRef,
    library: LibraryPort,
    failed: list[dict[str, str]],
    network_streak: int,
) -> tuple[bytes | None, bool, int]:
    try:
        data = await library.read_bytes(ref, MAX_DOWNLOAD_BYTES)
    except MuseProblem as error:
        stop = _record_media_failure(error, name, failed, network_streak)
        if _is(error, network):
            network_streak += 1
        else:
            network_streak = 0
        return None, stop, network_streak
    return data, False, 0


def _record_media_failure(
    error: MuseProblem,
    name: str,
    failed: list[dict[str, str]],
    network_streak: int,
) -> bool:
    """Record an item failure, returning whether a rate limit stopped the run.

    A rate-limited item is not recorded: it stays in the report's ``remaining``.
    """
    if _is(error, not_logged_in):
        raise error
    if _is(error, rate_limited):
        return True
    if not isinstance(error, RequestFailed):
        if any(_is(error, kind) for kind in _ITEM_FAILURES):
            failed.append({"name": name, "type": error.problem.type})
            return False
        raise error
    if _is(error, network) and network_streak + 1 == _OUTAGE_STREAK:
        raise error
    failed.append({"name": name, "type": error.problem.type})
    return False


def _transcript_truncated(transcript: Transcript) -> bool:
    return transcript.more or len(transcript.messages) >= SHOW_MAX
