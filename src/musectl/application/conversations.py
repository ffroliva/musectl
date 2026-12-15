"""List, show and sync the account's conversations."""

from __future__ import annotations

from dataclasses import dataclass

from musectl.application.ports import CachePort, ConversationPort
from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    Cursor,
    Transcript,
    transcript_cursor,
)
from musectl.domain.problem import (
    PROBLEM_BASE,
    MuseProblem,
    ProblemKind,
    invalid_input,
    not_found,
    protocol_changed,
    rate_limited,
)

LIST_MAX = 200
SHOW_MAX = 500
# Leaves room in the 500-request budget for the session, the list and some retries.
SYNC_ALL_MAX = 400
_NEVER = object()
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


@dataclass(frozen=True)
class SyncAllOutcome:
    synced: int
    unchanged: int
    failed: int
    remaining: int
    messages_saved: int
    stopped: bool


@dataclass
class _Tally:
    synced: int = 0
    unchanged: int = 0
    failed: int = 0
    planned: int = 0
    saved: int = 0
    stopped: bool = False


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
        cache.save_conversations(account, [r.summary for r in rows])
        cache.remember_account_key(account)
    return rows


def cached_conversations(cache: CachePort, limit: int) -> list[ConversationRow]:
    _limit(limit, LIST_MAX, "chat list")
    items = cache.conversations(_cached_account(cache), limit)
    return [ConversationRow(item) for item in items]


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
        cache.apply_transcript(account, transcript)
        cache.remember_account_key(account)
    return Shown(transcript, transcript_cursor(transcript))


def cached_transcript(
    cache: CachePort, conversation: ConversationId | None, limit: int
) -> Shown:
    _limit(limit, SHOW_MAX, "chat show")
    transcript = cache.transcript(_cached_account(cache), conversation, limit)
    return Shown(transcript, transcript_cursor(transcript))


async def sync_conversation(
    port: ConversationPort,
    cache: CachePort,
    conversation: ConversationId | None,
    from_beginning: bool,
) -> SyncOutcome:
    """Re-read the latest window and upsert it. Re-running changes nothing."""
    cache.last_account_key()  # refuses a cache that is off before anything is sent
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


def _is(error: MuseProblem, *kinds: ProblemKind) -> bool:
    return error.problem.type in {PROBLEM_BASE + kind.slug for kind in kinds}


def _target(row: ConversationRow) -> ConversationId | None:
    return None if row.primary else row.summary.id


def _plan(
    rows: list[ConversationRow], cache: CachePort, account: str
) -> list[ConversationRow]:
    """The rows to sync: never-synced ones first, then those changed since their sync."""
    known = {c.id: c.updated_at for c in cache.conversations(account, 10**6)}

    def synced(row: ConversationRow) -> bool:
        return cache.cursor(account, _target(row)) != Cursor()

    todo = [
        r
        for r in rows
        if not (synced(r) and known.get(r.summary.id, _NEVER) == r.summary.updated_at)
    ]
    return sorted(todo, key=synced)


async def sync_all(
    conversations: ConversationPort, cache: CachePort, max_chats: int
) -> SyncAllOutcome:
    """Sync up to ``max_chats`` chats in one session, skipping the unchanged ones.

    A rate limit or a used-up request budget stops it cleanly with the rest counted;
    a chat that is gone or unreadable is counted as failed and the run goes on.
    """
    if not 1 <= max_chats <= SYNC_ALL_MAX:
        raise invalid_input(f"--max-chats must be between 1 and {SYNC_ALL_MAX}")
    cache.last_account_key()  # refuses a cache that is off before anything is sent
    tally = _Tally()
    try:
        async with conversations.session():
            await _sync_listed(conversations, cache, max_chats, tally)
    except MuseProblem as error:
        if not _is(error, rate_limited):
            raise
        tally.stopped = True
    return SyncAllOutcome(
        tally.synced,
        tally.unchanged,
        tally.failed,
        tally.planned - tally.synced - tally.failed,
        tally.saved,
        tally.stopped,
    )


async def _sync_listed(
    conversations: ConversationPort, cache: CachePort, max_chats: int, tally: _Tally
) -> None:
    rows = await conversations.list_conversations(max_chats)
    account = await conversations.account_key()
    todo = _plan(rows, cache, account)
    tally.unchanged, tally.planned = len(rows) - len(todo), len(todo)
    for row in todo:
        try:
            done = await sync_conversation(conversations, cache, _target(row), False)
        except MuseProblem as error:
            if not _is(error, not_found, protocol_changed):
                raise
            tally.failed += 1
            continue
        cache.save_conversations(account, [row.summary])
        tally.synced += 1
        tally.saved += done.messages_saved
