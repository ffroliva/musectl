import asyncio

import pytest

from musectl.adapters.sqlite import CacheStore
from musectl.application.conversations import (
    LIST_MAX,
    SHOW_MAX,
    cached_conversations,
    cached_transcript,
    list_conversations,
    show_transcript,
    sync_all,
    sync_conversation,
)
from musectl.domain.conversation import ConversationId, Cursor
from musectl.domain.problem import MuseProblem, network, rate_limited
from tests.fake_conversations import ACCOUNT, FakeConversations, message, row

CHAT = ConversationId("s-1")


@pytest.fixture
def cache(tmp_path):
    return CacheStore(tmp_path / "cache.db", "store")


def go(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("limit", [0, -1, LIST_MAX + 1])
def test_list_refuses_a_bad_limit_before_calling_the_port(cache, limit):
    port = FakeConversations()
    list_conversations_arg = list_conversations(port, cache, limit)
    with pytest.raises(MuseProblem) as exc:
        go(list_conversations_arg)
    assert exc.value.problem.exit_code == 2
    assert port.calls == []


@pytest.mark.parametrize("limit", [0, SHOW_MAX + 1])
def test_show_refuses_a_bad_limit_before_calling_the_port(cache, limit):
    port = FakeConversations()
    show_transcript_arg = show_transcript(port, cache, CHAT, limit)
    with pytest.raises(MuseProblem):
        go(show_transcript_arg)
    assert port.calls == []


def test_list_writes_through_and_remembers_the_account(cache):
    port = FakeConversations([row("s-1", "One"), row("s-2", "Two", pinned=True)])
    rows = go(list_conversations(port, cache, 10))
    assert [r.summary.title for r in rows] == ["One", "Two"]
    assert {c.title for c in cache.conversations(ACCOUNT, 10)} == {"One", "Two"}
    assert cache.last_account_key() == ACCOUNT


def test_list_without_a_cache_just_reads(cache):
    port = FakeConversations([row("s-1")])
    assert len(go(list_conversations(port, None, 10))) == 1


def test_list_with_the_cache_off_writes_nothing(tmp_path):
    off = CacheStore(tmp_path / "cache.db", "off")
    go(list_conversations(FakeConversations([row("s-1")]), off, 10))
    assert not (tmp_path / "cache.db").exists()


def test_cached_list_reads_back_what_a_read_stored(cache):
    go(list_conversations(FakeConversations([row("s-1", "One")]), cache, 10))
    rows = cached_conversations(cache, 10)
    assert [r.summary.title for r in rows] == ["One"]
    assert rows[0].unread == 0


def test_cached_reads_need_something_cached(cache):
    with pytest.raises(MuseProblem) as exc:
        cached_conversations(cache, 10)
    assert exc.value.problem.exit_code == 2
    assert "nothing cached yet; run musectl chat sync" in exc.value.problem.detail
    with pytest.raises(MuseProblem):
        cached_transcript(cache, CHAT, 10)


def test_cached_reads_refuse_when_the_cache_is_off(tmp_path):
    cache_store_arg = CacheStore(tmp_path / "c.db", "off")
    with pytest.raises(MuseProblem) as exc:
        cached_conversations(cache_store_arg, 10)
    assert "off" in exc.value.problem.detail


def test_show_returns_the_transcript_and_its_cursor_and_stores_it(cache):
    port = FakeConversations(messages=(message("m1", 4), message("m2", 9)))
    shown = go(show_transcript(port, cache, CHAT, 50))
    assert [m.id for m in shown.transcript.messages] == ["m1", "m2"]
    assert shown.cursor == Cursor(9, "m2")
    assert ("transcript", CHAT, 50) in port.calls
    assert [m.id for m in cache.transcript(ACCOUNT, CHAT, 10).messages] == ["m1", "m2"]


def test_show_cursor_stops_before_an_unfinished_message(cache):
    port = FakeConversations(
        messages=(message("m1", 4), message("m2", 9, complete=False))
    )
    assert go(show_transcript(port, cache, None, 50)).cursor == Cursor(4, "m1")


def test_cached_show_never_calls_a_port(cache):
    port = FakeConversations(messages=(message("m1", 4),))
    go(show_transcript(port, cache, CHAT, 50))
    shown = cached_transcript(cache, CHAT, 50)
    assert [m.id for m in shown.transcript.messages] == ["m1"]
    assert shown.cursor == Cursor(4, "m1")


def test_sync_reports_what_it_saved_and_is_idempotent(cache):
    port = FakeConversations(messages=(message("m1", 4), message("m2", 9)))
    first = go(sync_conversation(port, cache, CHAT, False))
    again = go(sync_conversation(port, cache, CHAT, False))
    assert (first.messages_saved, first.removed, first.cursor) == (
        2,
        0,
        Cursor(9, "m2"),
    )
    assert again == first
    assert len(cache.transcript(ACCOUNT, CHAT, 50).messages) == 2
    assert cache.last_account_key() == ACCOUNT


def test_sync_keeps_messages_that_left_the_window_unless_from_beginning(cache):
    port = FakeConversations(messages=(message("m1", 4), message("m2", 9)))
    go(sync_conversation(port, cache, CHAT, False))
    port.messages = (message("m2", 9),)
    kept = go(sync_conversation(port, cache, CHAT, False))
    assert kept.removed == 0
    assert len(cache.transcript(ACCOUNT, CHAT, 50).messages) == 2
    full = go(sync_conversation(port, cache, CHAT, True))
    assert full.removed == 1
    assert [m.id for m in cache.transcript(ACCOUNT, CHAT, 50).messages] == ["m2"]


def test_sync_from_beginning_keeps_older_messages_when_history_has_more(cache):
    port = FakeConversations(messages=(message("m1", 4), message("m2", 9)))
    go(sync_conversation(port, cache, CHAT, False))
    port.messages, port.more = (message("m2", 9),), True
    outcome = go(sync_conversation(port, cache, CHAT, True))
    assert outcome.removed == 0
    assert len(cache.transcript(ACCOUNT, CHAT, 50).messages) == 2


def test_sync_from_beginning_removes_nothing_when_a_partial_page_has_no_sequences(
    cache,
):
    from dataclasses import replace

    port = FakeConversations(messages=(message("m1", 4), message("m2", 9)))
    go(sync_conversation(port, cache, CHAT, False))
    port.messages = (replace(message("m3", 0), event_seq=None),)
    port.more = True
    outcome = go(sync_conversation(port, cache, CHAT, True))
    assert outcome.removed == 0
    assert len(cache.transcript(ACCOUNT, CHAT, 50).messages) == 3


def test_sync_never_moves_the_cursor_back(cache):
    port = FakeConversations(messages=(message("m1", 4), message("m2", 9)))
    go(sync_conversation(port, cache, CHAT, False))
    port.messages = (message("m1", 4),)
    assert go(sync_conversation(port, cache, CHAT, True)).cursor == Cursor(9, "m2")


def test_sync_stops_the_cursor_at_an_unfinished_message(cache):
    port = FakeConversations(
        messages=(message("m1", 4), message("m2", 9, complete=False))
    )
    assert go(sync_conversation(port, cache, CHAT, False)).cursor == Cursor(4, "m1")


def test_sync_with_the_cache_off_is_refused(tmp_path):
    off = CacheStore(tmp_path / "cache.db", "off")
    sync_conversation_arg = sync_conversation(FakeConversations(), off, CHAT, False)
    with pytest.raises(MuseProblem) as exc:
        go(sync_conversation_arg)
    assert exc.value.problem.exit_code == 2


def test_show_without_a_cache_just_reads():
    port = FakeConversations(messages=(message("m1", 4),))
    assert go(show_transcript(port, None, CHAT, 50)).cursor == Cursor(4, "m1")


def test_full_sync_keeps_older_messages_when_the_window_is_full(cache):
    from musectl.application.conversations import SHOW_MAX
    from musectl.domain.conversation import Transcript

    cache.apply_transcript(ACCOUNT, Transcript(CHAT, (message("old", 1),)))
    window = tuple(message(f"m{i}", 10 + i) for i in range(SHOW_MAX))
    port = FakeConversations(messages=window)
    outcome = go(sync_conversation(port, cache, CHAT, True))
    assert outcome.removed == 0
    assert "old" in {m.id for m in cache.transcript(ACCOUNT, CHAT, 10**6).messages}


def test_sync_with_the_cache_off_asks_nothing_of_muse(tmp_path):
    off = CacheStore(tmp_path / "cache.db", "off")
    port = FakeConversations()
    sync_conversation_arg = sync_conversation(port, off, CHAT, False)
    with pytest.raises(MuseProblem):
        go(sync_conversation_arg)
    assert port.calls == []


class _Limited(FakeConversations):
    """Refuses the transcript read numbered ``refuse_at`` (from 1) with ``error``."""

    def __init__(self, refuse_at: int, error: MuseProblem, **kwargs) -> None:
        super().__init__(**kwargs)
        self.refuse_at = refuse_at
        self.refusal = error
        self.reads = 0

    async def transcript(self, conversation, limit):
        self.reads += 1
        if self.reads == self.refuse_at:
            raise self.refusal
        return await super().transcript(conversation, limit)


_ROWS = [row(None, "Main", primary=True), row("s-2"), row("s-3")]
_MESSAGES = (message("m1", 1), message("m2", 2))


def test_sync_all_copies_every_chat_and_the_main_one_as_main(cache):
    port = FakeConversations(list(_ROWS), _MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert (done.synced, done.remaining, done.messages_saved) == (3, 0, 6)
    read = [c[1] for c in port.calls if c[0] == "transcript"]
    assert read == [None, ConversationId("s-2"), ConversationId("s-3")]
    assert ("list", 100) in port.calls


def test_sync_all_stops_on_budget_and_reports_remaining(cache):
    refusal = rate_limited("request budget of 500 used up; run the command again")
    port = _Limited(2, refusal, rows=list(_ROWS), messages=_MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert (done.synced, done.remaining, done.messages_saved) == (1, 2, 2)
    assert len(cache.transcript(ACCOUNT, None, 10).messages) == 2


def test_sync_all_raises_any_other_problem(cache):
    port = _Limited(1, network("down"), rows=list(_ROWS), messages=_MESSAGES)
    with pytest.raises(MuseProblem) as raised:
        go(sync_all(port, cache, 100))
    assert raised.value.problem.type.endswith("#network")


@pytest.mark.parametrize("max_chats", [0, 501])
def test_sync_all_refuses_a_bad_max_chats_before_calling_the_port(cache, max_chats):
    port = FakeConversations(list(_ROWS))
    refused = sync_all(port, cache, max_chats)
    with pytest.raises(MuseProblem) as raised:
        go(refused)
    assert raised.value.problem.exit_code == 2
    assert port.calls == []
