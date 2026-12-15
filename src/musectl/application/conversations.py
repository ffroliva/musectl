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
    invalid_input,
    rate_limited,
)

LIST_MAX = 200
SHOW_MAX = 500
SYNC_ALL_MAX = 500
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
    remaining: int
    messages_saved: int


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


async def sync_all(
    conversations: ConversationPort, cache: CachePort, max_chats: int
) -> SyncAllOutcome:
    """Sync up to ``max_chats`` chats; a rate limit stops it with the rest counted."""
    if not 1 <= max_chats <= SYNC_ALL_MAX:
        raise invalid_input(f"--max-chats must be between 1 and {SYNC_ALL_MAX}")
    cache.last_account_key()  # refuses a cache that is off before anything is sent
    rows = await conversations.list_conversations(max_chats)
    synced = saved = 0
    for row in rows:
        target = None if row.primary else row.summary.id
        try:
            done = await sync_conversation(conversations, cache, target, False)
        except MuseProblem as error:
            if error.problem.type != PROBLEM_BASE + rate_limited.slug:
                raise
            break
        synced += 1
        saved += done.messages_saved
    return SyncAllOutcome(synced, len(rows) - synced, saved)
