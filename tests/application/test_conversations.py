import asyncio
from datetime import timedelta

import pytest

from musectl.adapters.sqlite import CacheStore
from musectl.application.conversations import (
    LIST_MAX,
    SHOW_MAX,
    SYNC_ALL_MAX,
    cached_conversations,
    cached_transcript,
    list_conversations,
    show_transcript,
    sync_all,
    sync_conversation,
)
from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    ConversationSummary,
    Cursor,
)
from musectl.domain.problem import (
    MuseProblem,
    ProblemKind,
    RequestFailed,
    busy,
    network,
    not_found,
    not_logged_in,
    protocol_changed,
    rate_limited,
)
from tests.fake_conversations import (
    ACCOUNT,
    STAMP,
    FakeConversations,
    message,
    row,
)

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


_Refusals = dict[ConversationId | None, MuseProblem]


class _Refusing(FakeConversations):
    """Refuses the transcript reads of the chats named in ``refusals``."""

    def __init__(self, refusals: dict[ConversationId | None, MuseProblem], **kwargs):
        super().__init__(**kwargs)
        self.refusals = refusals

    async def transcript(self, conversation, limit):
        if conversation in self.refusals:
            self.calls.append(("transcript", conversation, limit))
            raise self.refusals.pop(conversation)
        return await super().transcript(conversation, limit)


_ROWS = [row(None, "Main", primary=True), row("s-2"), row("s-3"), row("s-4")]
_MESSAGES = (message("m1", 1), message("m2", 2))
_LIMIT = rate_limited("request budget of 500 used up")


def _read(port) -> list[ConversationId | None]:
    return [c[1] for c in port.calls if c[0] == "transcript"]


def _counts(done) -> tuple[int, int, int, int, int, bool]:
    return (
        done.synced,
        done.unchanged,
        done.failed,
        done.remaining,
        done.messages_saved,
        done.stopped,
    )


def test_sync_all_copies_every_chat_in_one_session(cache):
    port = FakeConversations(list(_ROWS), _MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert _counts(done) == (4, 0, 0, 0, 8, False)
    assert _read(port) == [None, *(ConversationId(i) for i in ("s-2", "s-3", "s-4"))]
    lists = [c for c in port.calls if c[0] == "list"]
    assert len(lists) == 1  # every conversation, in one request
    assert isinstance(lists[0][1], int)
    assert lists[0][1] >= 10_000
    assert port.calls[0] == ("session",)


def test_sync_all_saves_each_chat_title_and_date(cache):
    go(sync_all(FakeConversations(list(_ROWS), _MESSAGES), cache, 100))
    saved = {c.id: c for c in cache.conversations(ACCOUNT, 10)}
    assert saved[ConversationId("s-3")].title == "A chat"
    assert saved[ConversationId("s-3")].updated_at is not None


def test_sync_all_stops_on_budget_and_reports_remaining(cache):
    port = _Refusing(
        {ConversationId("s-2"): _LIMIT}, rows=list(_ROWS), messages=_MESSAGES
    )
    done = go(sync_all(port, cache, 100))
    assert _counts(done) == (1, 0, 0, 3, 2, True)
    assert len(cache.transcript(ACCOUNT, None, 10).messages) == 2


def test_a_rerun_continues_after_the_chats_already_synced(cache):
    first = _Refusing(
        {ConversationId("s-3"): _LIMIT}, rows=list(_ROWS), messages=_MESSAGES
    )
    assert go(sync_all(first, cache, 100)).synced == 2
    second = FakeConversations(list(_ROWS), _MESSAGES)
    done = go(sync_all(second, cache, 100))
    assert _read(second) == [ConversationId("s-3"), ConversationId("s-4")]
    assert _counts(done) == (2, 2, 0, 0, 4, False)


def test_a_changed_chat_is_synced_again_after_never_synced_ones(cache):
    go(sync_all(FakeConversations(_ROWS[:2], _MESSAGES), cache, 100))
    changed = ConversationRow(
        ConversationSummary(ConversationId("s-2"), "A chat", STAMP + timedelta(hours=1))
    )
    port = FakeConversations([_ROWS[0], changed, _ROWS[2]], _MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert _read(port) == [ConversationId("s-3"), ConversationId("s-2")]
    assert (done.synced, done.unchanged) == (2, 1)


def _later(base: ConversationRow) -> ConversationRow:
    summary = base.summary
    newer = ConversationSummary(summary.id, summary.title, STAMP + timedelta(hours=1))
    return ConversationRow(newer, base.primary)


def test_a_chat_listed_newer_after_its_sync_is_synced_again(cache):
    go(sync_all(FakeConversations(list(_ROWS), _MESSAGES), cache, 100))
    rows = [_ROWS[0], _later(_ROWS[1]), _ROWS[2], _ROWS[3]]
    go(list_conversations(FakeConversations(rows), cache, 10))  # chat list
    port = FakeConversations(rows, _MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert _read(port) == [ConversationId("s-2")]
    assert (done.synced, done.unchanged) == (1, 3)


def test_the_main_chat_is_skipped_until_it_changes(cache):
    main = row("s-main", "Main", primary=True)
    go(sync_all(FakeConversations([main], _MESSAGES), cache, 100))
    unchanged = FakeConversations([main], _MESSAGES)
    assert go(sync_all(unchanged, cache, 100)).unchanged == 1
    assert _read(unchanged) == []
    changed = FakeConversations([_later(main)], _MESSAGES)
    go(list_conversations(changed, cache, 10))
    go(sync_all(changed, cache, 100))
    assert _read(changed) == [None]


def _chats(count: int) -> list[ConversationRow]:
    return [row(f"c-{i:03}") for i in range(count)]


def test_max_chats_caps_the_chats_synced_not_listed(cache):
    first = FakeConversations(_chats(6), _MESSAGES)
    done = go(sync_all(first, cache, 4))
    assert (done.synced, done.unchanged, done.remaining) == (4, 0, 2)
    second = FakeConversations(_chats(6), _MESSAGES)
    done = go(sync_all(second, cache, 4))
    assert (done.synced, done.unchanged, done.remaining) == (2, 4, 0)
    assert _read(second) == [ConversationId(f"c-{i:03}") for i in range(4, 6)]


def test_a_chat_without_a_listed_time_is_synced_every_run(cache):
    undated = ConversationRow(ConversationSummary(ConversationId("s-9"), "x", None))
    for _ in range(2):
        port = FakeConversations([undated], _MESSAGES)
        go(sync_all(port, cache, 100))
        assert _read(port) == [ConversationId("s-9")]


def _one_read_failed(kind: ProblemKind) -> MuseProblem:
    return RequestFailed(kind("HTTP status 502 from Muse at /chat/history").problem)


@pytest.mark.parametrize("kind", [network, busy])
def test_one_failed_read_is_counted_and_the_run_goes_on(cache, kind):
    refusals: _Refusals = {ConversationId("s-2"): _one_read_failed(kind)}
    port = _Refusing(refusals, rows=list(_ROWS), messages=_MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert (done.synced, done.failed) == (3, 1)


@pytest.mark.parametrize(
    "error",
    [
        _one_read_failed(not_logged_in),
        network("closed while communicating with Muse"),
        protocol_changed("malformed while communicating with Muse"),
    ],
    ids=["session-expired", "connection-closed", "connection-broken"],
)
def test_a_lost_session_or_connection_stops_the_run_with_counts(cache, error):
    port = _Refusing(
        {ConversationId("s-2"): error}, rows=list(_ROWS), messages=_MESSAGES
    )
    done = go(sync_all(port, cache, 100))
    assert _counts(done) == (1, 0, 0, 3, 2, True)
    assert done.problem == error.problem


def test_a_failed_chat_comes_last_on_the_next_run(cache):
    refusals: _Refusals = {ConversationId("s-2"): _one_read_failed(network)}
    go(sync_all(_Refusing(refusals, rows=_ROWS[:3], messages=_MESSAGES), cache, 100))
    rows = [_ROWS[0], _ROWS[1], _later(_ROWS[2]), _ROWS[3]]
    port = FakeConversations(rows, _MESSAGES)
    go(sync_all(port, cache, 100))
    assert _read(port) == [
        ConversationId("s-4"),  # never synced
        ConversationId("s-3"),  # changed since its sync
        ConversationId("s-2"),  # failed last time
    ]


@pytest.mark.parametrize("kind", [not_found, protocol_changed])
def test_one_bad_chat_is_counted_and_the_run_goes_on(cache, kind):
    bad = _one_read_failed(kind)
    port = _Refusing({ConversationId("s-2"): bad}, rows=list(_ROWS), messages=_MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert _counts(done) == (3, 0, 1, 0, 6, False)


def test_a_rate_limit_before_the_list_stops_cleanly(cache):
    port = FakeConversations(list(_ROWS), _MESSAGES)
    port.list_error = _LIMIT
    done = go(sync_all(port, cache, 100))
    assert _counts(done) == (0, 0, 0, None, 0, True)  # what is left is unknown
    assert done.problem is None  # a rate limit is a clean stop


_FIVE = [*_ROWS, row("s-5")]


def test_three_network_failures_in_a_row_stop_the_run(cache):
    refusals: _Refusals = {
        ConversationId(i): _one_read_failed(network) for i in ("s-2", "s-3", "s-4")
    }
    port = _Refusing(refusals, rows=list(_FIVE), messages=_MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert _counts(done) == (1, 0, 0, 4, 2, True)
    assert done.problem is not None
    assert done.problem.type.endswith("#network")
    assert not any(mark.failed for mark in cache.sync_marks(ACCOUNT).values())


def test_two_network_failures_then_a_success_count_as_failed(cache):
    refusals: _Refusals = {
        ConversationId(i): _one_read_failed(network) for i in ("s-2", "s-3")
    }
    port = _Refusing(refusals, rows=list(_FIVE), messages=_MESSAGES)
    done = go(sync_all(port, cache, 100))
    assert _counts(done) == (3, 0, 2, 0, 6, False)
    failed = {c for c, mark in cache.sync_marks(ACCOUNT).items() if mark.failed}
    assert failed == {ConversationId("s-2"), ConversationId("s-3")}


@pytest.mark.parametrize("max_chats", [0, SYNC_ALL_MAX + 1])
def test_sync_all_refuses_a_bad_max_chats_before_calling_the_port(cache, max_chats):
    port = FakeConversations(list(_ROWS))
    refused = sync_all(port, cache, max_chats)
    with pytest.raises(MuseProblem) as raised:
        go(refused)
    assert raised.value.problem.exit_code == 2
    assert port.calls == []


def test_sync_all_leaves_room_in_the_request_budget():
    from musectl.adapters.noise.pacer import Pacer

    # One session open, one list, one read per chat, plus the retries of a few reads.
    assert Pacer().budget >= SYNC_ALL_MAX + 2 + 3 * 10


def test_policy_change_resyncs_marked_chats(tmp_path):
    from musectl.application.search import search_messages

    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    redacted = CacheStore(path, "redacted")
    rows = [row("s-2", "Secret")]
    messages = (message("m1", 1, "zanzibar"),)

    go(sync_all(FakeConversations(rows, messages), store, 100))
    assert len(search_messages(store, "zanzibar", 20, None).hits) == 1

    done = go(sync_all(FakeConversations(rows, messages), redacted, 100))
    assert (done.synced, done.unchanged) == (1, 0)
    assert search_messages(redacted, "zanzibar", 20, None).hits == []

    restored = go(sync_all(FakeConversations(rows, messages), store, 100))
    assert (restored.synced, restored.unchanged) == (1, 0)
    assert [
        h.message_id for h in search_messages(store, "zanzibar", 20, None).hits
    ] == ["m1"]


@pytest.mark.parametrize("policy", ["store", "redacted"])
def test_same_policy_keeps_marks(tmp_path, policy):
    cache = CacheStore(tmp_path / "cache.db", policy)
    rows = [row("s-2", "A chat")]
    messages = (message("m1", 1, "zanzibar"),)

    first = go(sync_all(FakeConversations(rows, messages), cache, 100))
    assert (first.synced, first.unchanged) == (1, 0)

    port = FakeConversations(rows, messages)
    second = go(sync_all(port, cache, 100))
    assert (second.synced, second.unchanged) == (0, 1)
    assert _read(port) == []


def test_partial_sync_after_policy_change_finishes_remaining_chats(tmp_path):
    from musectl.application.search import search_messages

    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    redacted = CacheStore(path, "redacted")
    rows = [row("s-2", "One"), row("s-3", "Two")]
    messages = (message("m1", 1, "zanzibar"),)

    go(sync_all(FakeConversations(rows, messages), store, 100))
    assert len(search_messages(store, "zanzibar", 20, None).hits) == 2

    first = go(sync_all(FakeConversations(rows, messages), redacted, 1))
    assert (first.synced, first.unchanged, first.remaining) == (1, 0, 1)

    second = go(sync_all(FakeConversations(rows, messages), redacted, 1))
    assert (second.synced, second.unchanged, second.remaining) == (1, 1, 0)
    assert search_messages(redacted, "zanzibar", 20, None).hits == []


def test_redacted_sync_all_optimizes_the_search_index_once(tmp_path, monkeypatch):
    import sqlite3

    from musectl.adapters.sqlite import db as cache_db

    path = tmp_path / "cache.db"
    rows = [row("s-2", "One"), row("s-3", "Two"), row("s-4", "Three")]
    messages = (message("m1", 1, "zanzibarword"),)
    go(sync_all(FakeConversations(rows, messages), CacheStore(path, "store"), 100))

    real_connect = sqlite3.connect
    statements: list[str] = []

    def traced(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(cache_db.sqlite3, "connect", traced)
    redacted = CacheStore(path, "redacted")
    done = go(sync_all(FakeConversations(rows, messages), redacted, 100))
    assert (done.synced, done.unchanged) == (3, 0)
    optimizes = [s for s in statements if s == cache_db.OPTIMIZE_SEARCH_INDEX]
    assert len(optimizes) == 1
    raw = b"".join(
        p.read_bytes() for p in (path, path.with_name(path.name + "-wal")) if p.exists()
    )
    assert b"zanzibarword" not in raw


def test_single_chat_sync_under_other_policy_invalidates_sync_all_mark(tmp_path):
    from musectl.application.search import search_messages

    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    redacted = CacheStore(path, "redacted")
    rows = [row("s-2", "Secret")]
    messages = (message("m1", 1, "zanzibar"),)

    go(sync_all(FakeConversations(rows, messages), redacted, 100))
    go(
        sync_conversation(
            FakeConversations(rows, messages), store, ConversationId("s-2"), False
        )
    )
    assert len(search_messages(store, "zanzibar", 20, None).hits) == 1

    done = go(sync_all(FakeConversations(rows, messages), redacted, 100))
    assert (done.synced, done.unchanged) == (1, 0)
    assert search_messages(redacted, "zanzibar", 20, None).hits == []


def test_show_under_other_policy_invalidates_mark_and_redacted_show_compacts(tmp_path):
    from musectl.application.search import search_messages

    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    redacted = CacheStore(path, "redacted")
    rows = [row("s-2", "Secret")]
    messages = (message("m1", 1, "zanzibarword"),)

    go(sync_all(FakeConversations(rows, messages), redacted, 100))
    go(
        show_transcript(
            FakeConversations(rows, messages), store, ConversationId("s-2"), 20
        )
    )
    assert len(search_messages(store, "zanzibarword", 20, None).hits) == 1

    go(
        show_transcript(
            FakeConversations(rows, messages), redacted, ConversationId("s-2"), 20
        )
    )
    assert search_messages(redacted, "zanzibarword", 20, None).hits == []
    raw = b"".join(
        p.read_bytes() for p in (path, path.with_name(path.name + "-wal")) if p.exists()
    )
    assert b"zanzibarword" not in raw

    done = go(sync_all(FakeConversations(rows, messages), redacted, 100))
    assert (done.synced, done.unchanged) == (1, 0)


def test_redacted_sync_all_compacts_when_stopped_early(tmp_path):
    path = tmp_path / "cache.db"
    rows = [row("s-2", "One"), row("s-3", "Two")]
    go(
        sync_conversation(
            FakeConversations(messages=(message("m1", 1, "firstsecret"),)),
            CacheStore(path, "store"),
            ConversationId("s-2"),
            False,
        )
    )
    port = _Refusing(
        {ConversationId("s-3"): _LIMIT},
        rows=rows,
        messages=(message("m1", 1, "firstsecret"),),
    )
    done = go(sync_all(port, CacheStore(path, "redacted"), 100))
    assert (done.synced, done.remaining, done.stopped) == (1, 1, True)
    raw = b"".join(
        p.read_bytes() for p in (path, path.with_name(path.name + "-wal")) if p.exists()
    )
    assert b"firstsecret" not in raw


def _raw_cache(path):
    return b"".join(
        p.read_bytes() for p in (path, path.with_name(path.name + "-wal")) if p.exists()
    )


def test_redacted_sync_all_compacts_on_cancellation(tmp_path):
    class _Cancelling(FakeConversations):
        async def transcript(self, conversation, limit):
            if conversation == ConversationId("s-3"):
                raise asyncio.CancelledError
            return await super().transcript(conversation, limit)

    path = tmp_path / "cache.db"
    rows = [row("s-2", "One"), row("s-3", "Two")]
    go(
        sync_conversation(
            FakeConversations(messages=(message("m1", 1, "firstsecret"),)),
            CacheStore(path, "store"),
            ConversationId("s-2"),
            False,
        )
    )
    port = _Cancelling(rows=rows, messages=(message("m1", 1, "firstsecret"),))
    pending = sync_all(port, CacheStore(path, "redacted"), 100)
    with pytest.raises(asyncio.CancelledError):
        go(pending)
    assert b"firstsecret" not in _raw_cache(path)


def test_redacted_sync_conversation_compacts_when_post_apply_fails(
    tmp_path, monkeypatch
):
    path = tmp_path / "cache.db"
    messages = (message("m1", 1, "zanzibarword"),)
    go(
        sync_conversation(
            FakeConversations(messages=messages),
            CacheStore(path, "store"),
            CHAT,
            False,
        )
    )
    redacted = CacheStore(path, "redacted")

    def boom(_account):
        raise RuntimeError("meta write failed")

    monkeypatch.setattr(redacted, "remember_account_key", boom)
    pending = sync_conversation(
        FakeConversations(messages=messages), redacted, CHAT, False
    )
    with pytest.raises(RuntimeError, match="meta write failed"):
        go(pending)
    assert b"zanzibarword" not in _raw_cache(path)


def test_redacted_show_compacts_when_post_apply_fails(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    messages = (message("m1", 1, "zanzibarword"),)
    go(
        sync_conversation(
            FakeConversations(messages=messages),
            CacheStore(path, "store"),
            CHAT,
            False,
        )
    )
    redacted = CacheStore(path, "redacted")

    def boom(_account):
        raise RuntimeError("meta write failed")

    monkeypatch.setattr(redacted, "remember_account_key", boom)
    pending = show_transcript(FakeConversations(messages=messages), redacted, CHAT, 20)
    with pytest.raises(RuntimeError, match="meta write failed"):
        go(pending)
    assert b"zanzibarword" not in _raw_cache(path)


def test_failed_compaction_keeps_the_original_error(tmp_path, monkeypatch):
    redacted = CacheStore(tmp_path / "cache.db", "redacted")

    def held_lock() -> None:
        raise busy("another musectl process is using the local cache")

    class _SignedOut(FakeConversations):
        async def transcript(self, conversation, limit):
            raise not_logged_in("the session has expired")

    monkeypatch.setattr(redacted, "compact_search_index", held_lock)
    pending = sync_conversation(_SignedOut(), redacted, CHAT, False)
    with pytest.raises(MuseProblem) as exc:
        go(pending)
    assert exc.value.problem.type.endswith("#not-logged-in")


def test_failed_compaction_keeps_a_cancellation(tmp_path, monkeypatch):
    class _Cancelling(FakeConversations):
        async def transcript(self, conversation, limit):
            raise asyncio.CancelledError

    redacted = CacheStore(tmp_path / "cache.db", "redacted")

    def held_lock() -> None:
        raise busy("another musectl process is using the local cache")

    monkeypatch.setattr(redacted, "compact_search_index", held_lock)
    pending = sync_all(_Cancelling(rows=[row("s-2", "One")]), redacted, 100)
    with pytest.raises(asyncio.CancelledError):
        go(pending)


MAIN_ID = ConversationId("s-main")


def _main_chat_port() -> FakeConversations:
    return FakeConversations(
        [row("s-main", "Main", primary=True), row("s-2", "Other")],
        messages=(message("m1", 4), message("m2", 9)),
    )


def test_the_main_chat_read_by_its_id_is_cached_under_main(cache):
    port = _main_chat_port()
    go(list_conversations(port, cache, 10))

    go(show_transcript(port, cache, MAIN_ID, 10))
    go(sync_conversation(port, cache, MAIN_ID, False))

    assert cache.cached_chats(ACCOUNT) == 1
    assert [m.id for m in cached_transcript(cache, None, 10).transcript.messages] == [
        "m1",
        "m2",
    ]
    assert [
        m.id for m in cached_transcript(cache, MAIN_ID, 10).transcript.messages
    ] == [
        "m1",
        "m2",
    ]
    assert [r.summary.id for r in cached_conversations(cache, 10)].count(None) == 1
    assert MAIN_ID not in [r.summary.id for r in cached_conversations(cache, 10)]


def test_a_copy_of_the_main_chat_cached_by_id_merges_when_the_list_marks_it(cache):
    port = _main_chat_port()
    go(show_transcript(port, cache, MAIN_ID, 10))
    port.messages = (message("m2", 9), message("m3", 12))
    go(sync_conversation(port, cache, None, False))

    go(list_conversations(port, cache, 10))

    assert cache.cached_chats(ACCOUNT) == 1
    assert [m.id for m in cached_transcript(cache, None, 10).transcript.messages] == [
        "m1",
        "m2",
        "m3",
    ]
    assert cache.cursor(ACCOUNT, None).event_seq == 12


def test_sync_all_merges_a_copy_of_the_main_chat_cached_by_id(cache):
    port = _main_chat_port()
    go(show_transcript(port, cache, MAIN_ID, 10))

    go(sync_all(port, cache, 100))

    assert cache.cached_chats(ACCOUNT) == 2  # main and s-2
    assert MAIN_ID not in [r.summary.id for r in cached_conversations(cache, 10)]
