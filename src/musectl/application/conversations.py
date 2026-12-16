"""List, show and sync the account's conversations."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import cast

from musectl.application.library import MAX_DOWNLOAD_BYTES, SaveReport
from musectl.application.ports import (
    CachePort,
    ConversationPort,
    FileConflict,
    FolderPort,
    LibraryPort,
)
from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    Cursor,
    MediaLink,
    Message,
    SyncMark,
    Transcript,
    transcript_cursor,
)
from musectl.domain.library import MediaRef, WorkspaceFile, WorkspacePath
from musectl.domain.media_filter import MediaFilter, extension_of
from musectl.domain.problem import (
    PROBLEM_BASE,
    MuseProblem,
    ProblemDetails,
    ProblemKind,
    RequestFailed,
    busy,
    capture_failed,
    invalid_input,
    network,
    not_found,
    not_logged_in,
    protocol_changed,
    rate_limited,
)

LIST_MAX = 200
SHOW_MAX = 500
# Leaves room in the 500-request budget for the session, the list and some retries.
SYNC_ALL_MAX = 400
# `chat sync --all` lists every conversation; --max-chats caps only those it syncs.
_EVERY_CHAT = 1_000_000
# This many network failures in a row mean an outage, not chats that fail on their own.
_OUTAGE_STREAK = 3
# Failures that belong to one media item, so a download records them and goes on.
# protocol-changed is left out: a broken connection raises it too, and that ends the run.
_ITEM_FAILURES = (not_found, invalid_input, capture_failed)
NOTHING_CACHED = "nothing cached yet; run musectl chat sync"


@dataclass(frozen=True)
class Shown:
    transcript: Transcript
    cursor: Cursor


@dataclass(frozen=True)
class SyncOutcome:
    messages_saved: int
    removed: int
    cursor: Cursor


@dataclass
class SyncAllOutcome:
    """The counts of one ``chat sync --all`` run, filled in as it goes."""

    synced: int = 0
    unchanged: int = 0
    failed: int = 0
    # None until the chat list is read.
    remaining: int | None = None
    messages_saved: int = 0
    stopped: bool = False
    # Why it stopped, unless Muse's or musectl's request limit is the reason.
    problem: ProblemDetails | None = None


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


def _limit(value: int, highest: int, what: str) -> None:
    if not 1 <= value <= highest:
        raise invalid_input(f"{what} limit must be between 1 and {highest}")


def _cached_account(cache: CachePort) -> str:
    account = cache.last_account_key()
    if account is None:
        raise invalid_input(NOTHING_CACHED)
    return account


async def list_conversations(
    port: ConversationPort, cache: CachePort | None, limit: int
) -> list[ConversationRow]:
    _limit(limit, LIST_MAX, "chat list")
    rows = await port.list_conversations(limit)
    if cache is not None:
        account = await port.account_key()
        _remember_primary(cache, account, rows)
        cache.save_conversations(account, [r.summary for r in rows])
        cache.remember_account_key(account)
    return rows


def _remember_primary(
    cache: CachePort, account: str, rows: list[ConversationRow]
) -> None:
    # A read by the main chat's id then shares the main chat's cache key (issue #16).
    for row in rows:
        if row.primary and row.summary.id is not None:
            cache.remember_primary(account, row.summary.id)


def cached_conversations(cache: CachePort, limit: int) -> list[ConversationRow]:
    _limit(limit, LIST_MAX, "chat list")
    items = cache.conversations(_cached_account(cache), limit)
    return [ConversationRow(item) for item in items]


@contextmanager
def _compacting(cache: CachePort) -> Iterator[None]:
    try:
        yield
    except BaseException:
        # Best effort here: the error the command hit is the one to report.
        with suppress(MuseProblem):
            cache.compact_search_index()
        raise
    cache.compact_search_index()


async def show_transcript(
    port: ConversationPort,
    cache: CachePort | None,
    conversation: ConversationId | None,
    limit: int,
) -> Shown:
    _limit(limit, SHOW_MAX, "chat show")
    transcript = await port.transcript(conversation, limit)
    if cache is not None:
        account = await port.account_key()
        with _compacting(cache):
            cache.apply_transcript(account, transcript)
            cache.remember_account_key(account)
    return Shown(transcript, transcript_cursor(transcript))


def cached_transcript(
    cache: CachePort, conversation: ConversationId | None, limit: int
) -> Shown:
    _limit(limit, SHOW_MAX, "chat show")
    transcript = cache.transcript(_cached_account(cache), conversation, limit)
    return Shown(transcript, transcript_cursor(transcript))


async def _sync_one(
    port: ConversationPort,
    cache: CachePort,
    conversation: ConversationId | None,
    from_beginning: bool,
) -> SyncOutcome:
    transcript = await port.transcript(conversation, SHOW_MAX)
    account = await port.account_key()
    before = {m.id for m in cache.transcript(account, conversation, 10**6).messages}
    # A window that stops short of the start (full, or reported by has_more) counts only absences inside it.
    seqs = [m.event_seq for m in transcript.messages if m.event_seq is not None]
    partial = transcript.more or len(transcript.messages) >= SHOW_MAX
    since = min(seqs) if partial and seqs else None
    # A partial window with no sequence numbers cannot bound absences, so none count.
    bounded = not partial or since is not None
    cursor = cache.apply_transcript(
        account, transcript, full=from_beginning and bounded, since=since
    )
    cache.remember_account_key(account)
    after = {m.id for m in cache.transcript(account, conversation, 10**6).messages}
    return SyncOutcome(len(transcript.messages), len(before - after), cursor)


async def sync_conversation(
    port: ConversationPort,
    cache: CachePort,
    conversation: ConversationId | None,
    from_beginning: bool,
) -> SyncOutcome:
    """Re-read the latest window and upsert it. Re-running changes nothing."""
    cache.last_account_key()  # refuses a cache that is off before anything is sent
    with _compacting(cache):
        return await _sync_one(port, cache, conversation, from_beginning)


def _is(error: MuseProblem, *kinds: ProblemKind) -> bool:
    return error.problem.type in {PROBLEM_BASE + kind.slug for kind in kinds}


def _target(row: ConversationRow) -> ConversationId | None:
    return None if row.primary else row.summary.id


def _plan(
    rows: list[ConversationRow], marks: dict[ConversationId | None, SyncMark]
) -> list[ConversationRow]:
    """The rows to sync: never synced first, then changed since their sync, then failed."""

    def unchanged(row: ConversationRow) -> bool:
        mark = marks.get(_target(row))
        listed = row.summary.updated_at
        return mark is not None and listed is not None and mark.updated_at == listed

    def order(row: ConversationRow) -> tuple[bool, bool]:
        mark = marks.get(_target(row))
        return mark is not None and mark.failed, mark is not None

    return sorted((r for r in rows if not unchanged(r)), key=order)


def _one_chat_failed(error: MuseProblem) -> bool:
    """A failure that concerns one conversation, not the session or the connection."""
    return isinstance(error, RequestFailed) and _is(
        error, not_found, protocol_changed, network, busy
    )


async def sync_all(
    conversations: ConversationPort, cache: CachePort, max_chats: int
) -> SyncAllOutcome:
    """Sync up to ``max_chats`` new or changed chats in one session.

    A chat whose read fails on its own is counted as failed and the run goes on. Three
    network failures in a row stop it as an outage, and those chats stay unmarked. Any
    other problem stops it with the counts so far: a rate limit or a used-up request
    budget cleanly, anything else with ``problem`` set.
    """
    if not 1 <= max_chats <= SYNC_ALL_MAX:
        raise invalid_input(f"--max-chats must be between 1 and {SYNC_ALL_MAX}")
    cache.last_account_key()  # refuses a cache that is off before anything is sent
    outcome = SyncAllOutcome()
    try:
        with _compacting(cache):
            try:
                async with conversations.session():
                    await _sync_listed(conversations, cache, max_chats, outcome)
            except MuseProblem as error:
                outcome.stopped = True
                if not _is(error, rate_limited):
                    outcome.problem = error.problem
    except MuseProblem as error:
        outcome.stopped = True
        if outcome.problem is None:
            outcome.problem = error.problem
    return outcome


async def _sync_listed(
    conversations: ConversationPort,
    cache: CachePort,
    max_chats: int,
    outcome: SyncAllOutcome,
) -> None:
    rows = await conversations.list_conversations(_EVERY_CHAT)
    account = await conversations.account_key()
    _remember_primary(cache, account, rows)
    todo = _plan(rows, cache.sync_marks(account))
    outcome.unchanged, outcome.remaining = len(rows) - len(todo), len(todo)
    streak: list[ConversationId | None] = []  # network failures not yet counted
    for row in todo[:max_chats]:
        try:
            done = await _sync_one(conversations, cache, _target(row), False)
        except MuseProblem as error:
            if not _one_chat_failed(error):
                raise
            if not _is(error, network):
                _count_failed(cache, account, outcome, [_target(row)])
            elif len(streak) + 1 == _OUTAGE_STREAK:
                raise
            else:
                streak.append(_target(row))
                continue
        else:
            cache.save_conversations(account, [row.summary])
            cache.mark_synced(account, _target(row), row.summary.updated_at)
            outcome.synced += 1
            outcome.messages_saved += done.messages_saved
        _count_failed(cache, account, outcome, streak)
        streak.clear()
        outcome.remaining = len(todo) - outcome.synced - outcome.failed
    _count_failed(cache, account, outcome, streak)
    outcome.remaining = len(todo) - outcome.synced - outcome.failed


def _count_failed(
    cache: CachePort,
    account: str,
    outcome: SyncAllOutcome,
    targets: list[ConversationId | None],
) -> None:
    for target in targets:
        cache.mark_failed(account, target)
    outcome.failed += len(targets)
