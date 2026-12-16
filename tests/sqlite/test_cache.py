from datetime import UTC, datetime

import pytest

from musectl.adapters.sqlite import CacheStore, account_key
from musectl.domain.conversation import (
    ConversationId,
    ConversationSummary,
    Message,
    MessageRole,
    Transcript,
)
from musectl.domain.problem import MuseProblem


def msg(i, seq, complete=True):
    return Message(
        i, MessageRole.ASSISTANT, f"text {i}", (), datetime.now(UTC), complete, seq
    )


def test_store_cursor_reconcile_policy_and_isolation(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account = account_key("one")
    chat = ConversationId.parse("chat")
    transcript = Transcript(chat, (msg("1", 1), msg("2", 2, False)))
    assert store.apply_transcript(account, transcript).event_seq == 1
    assert store.transcript(account, chat, 10).messages == transcript.messages
    store.apply_transcript(account, Transcript(chat, (msg("1", 1),)), full=True)
    assert store.cursor(account, chat).event_seq == 1
    assert store.transcript(account_key("two"), chat, 10).messages == ()
    store.purge(account)


def test_off_and_redacted(tmp_path):
    account = account_key("one")
    chat = ConversationId.parse("chat")
    cache_store_arg = CacheStore(tmp_path / "off.db", "off")
    with pytest.raises(MuseProblem, match="cache is off"):
        cache_store_arg.cursor(account, chat)
    store = CacheStore(tmp_path / "redacted.db", "redacted")
    store.save_conversations(account, (ConversationSummary(chat, "secret", None),))
    assert store.conversations(account, 10)[0].title is None


def test_main_chat_uses_empty_storage_key(tmp_path):
    import sqlite3

    store = CacheStore(tmp_path / "cache.db", "store")
    store.apply_transcript(account_key("x"), Transcript(None, (msg("1", 1),)))
    with sqlite3.connect(store.path) as db:
        assert db.execute("select conversation_id from messages").fetchone()[0] == ""


def test_off_write_returns_empty_cursor_without_creating_database(tmp_path):
    store = CacheStore(tmp_path / "off.db", "off")
    cursor = store.apply_transcript(account_key("a"), Transcript(None, (msg("1", 1),)))
    assert cursor.event_seq == 0
    assert not store.path.exists()


def test_cached_transcript_returns_the_latest_messages_in_order(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account = account_key("one")
    chat = ConversationId.parse("chat")
    store.apply_transcript(
        account, Transcript(chat, tuple(msg(f"m{i}", i) for i in range(10)))
    )
    shown = store.transcript(account, chat, 3).messages
    assert [m.id for m in shown] == ["m7", "m8", "m9"]


def test_cached_transcript_preserves_question_marks_in_media_sources(tmp_path):
    from musectl.domain.conversation import MediaLink

    store = CacheStore(tmp_path / "cache.db", "store")
    message = Message(
        "media",
        MessageRole.ASSISTANT,
        "",
        (MediaLink("image", "workspace/What?.png"),),
        datetime.now(UTC),
    )
    store.apply_transcript(account_key("one"), Transcript(None, (message,)))

    cached = store.transcript(account_key("one"), None, 10)

    assert cached.messages[0].media[0].source == "workspace/What?.png"


def test_purge_removes_cached_text_whatever_the_policy(tmp_path):
    path = tmp_path / "cache.db"
    account = account_key("one")
    chat = ConversationId.parse("chat")
    CacheStore(path, "store").apply_transcript(
        account, Transcript(chat, (msg("1", 1),))
    )
    CacheStore(path, "off").purge()
    assert CacheStore(path, "store").transcript(account, chat, 10).messages == ()


def test_a_message_without_a_sequence_is_the_newest_in_a_limited_read(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account = account_key("one")
    chat = ConversationId.parse("chat")
    store.apply_transcript(
        account, Transcript(chat, (msg("1", 1), msg("2", 2), msg("pending", None)))
    )
    shown = store.transcript(account, chat, 2).messages
    assert [m.id for m in shown] == ["2", "pending"]


def test_a_vacuum_failure_after_the_deletes_does_not_fail_the_purge(
    tmp_path, monkeypatch
):
    import sqlite3

    from musectl.adapters.sqlite import conversations

    def locked(_path):
        raise sqlite3.OperationalError("database is locked")

    store = CacheStore(tmp_path / "cache.db", "store")
    account = account_key("one")
    store.apply_transcript(account, Transcript(None, (msg("1", 1),)))
    monkeypatch.setattr(conversations, "checkpoint_vacuum", locked)
    store.purge()
    assert store.transcript(account, None, 10).messages == ()


def test_the_main_chat_cached_by_id_merges_into_one_searchable_copy(tmp_path):
    from musectl.domain.search import SearchQuery

    store = CacheStore(tmp_path / "cache.db", "store")
    account = account_key("one")
    main_id = ConversationId.parse("s-main")
    store.apply_transcript(account, Transcript(main_id, (msg("1", 1), msg("2", 2))))
    store.apply_transcript(account, Transcript(None, (msg("2", 2), msg("3", 3))))

    store.remember_primary(account, main_id)

    hits = store.search(account, SearchQuery.parse("text"), 50, None)
    assert sorted(h.message_id for h in hits) == ["1", "2", "3"]
    assert {h.conversation_id for h in hits} == {None}
    by_id = store.search(account, SearchQuery.parse("text"), 50, main_id)
    assert len(by_id) == 3


def test_purging_an_account_forgets_its_main_chat_id(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account = account_key("one")
    main_id = ConversationId.parse("s-main")
    store.remember_primary(account, main_id)

    store.purge(account)
    store.apply_transcript(account, Transcript(main_id, (msg("1", 1),)))

    assert store.transcript(account, None, 10).messages == ()
    assert len(store.transcript(account, main_id, 10).messages) == 1


def test_a_new_main_chat_moves_the_previous_one_back_under_its_id(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account = account_key("one")
    first, second = ConversationId.parse("s-first"), ConversationId.parse("s-second")
    store.remember_primary(account, first)
    store.apply_transcript(account, Transcript(None, (msg("a", 1),)))
    store.apply_transcript(account, Transcript(second, (msg("b", 1),)))

    store.remember_primary(account, second)

    assert [m.id for m in store.transcript(account, None, 10).messages] == ["b"]
    assert [m.id for m in store.transcript(account, first, 10).messages] == ["a"]
    assert store.cursor(account, first).event_seq == 1


def _merged_store(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    return store, account_key("one"), ConversationId.parse("s-main")


def test_merging_the_main_chat_leaves_no_index_copy_under_its_id(tmp_path):
    import sqlite3

    store, account, main_id = _merged_store(tmp_path)
    store.apply_transcript(account, Transcript(main_id, (msg("1", 1),)))

    store.remember_primary(account, main_id)

    with sqlite3.connect(store.path) as db:
        left = db.execute(
            "SELECT count(*) FROM messages_fts WHERE conversation_id='s-main'"
        ).fetchone()[0]
        keys = db.execute(
            "SELECT count(*) FROM search_keys WHERE conversation_id='s-main'"
        ).fetchone()[0]
    assert (left, keys) == (0, 0)


def test_merging_keeps_the_finished_copy_of_a_message(tmp_path):
    store, account, main_id = _merged_store(tmp_path)
    store.apply_transcript(account, Transcript(None, (msg("5", 5, complete=False),)))
    store.apply_transcript(account, Transcript(main_id, (msg("5", 5),)))

    store.remember_primary(account, main_id)

    assert [m.complete for m in store.transcript(account, None, 10).messages] == [True]


def test_merging_keeps_the_main_chat_title_and_time(tmp_path):
    store, account, main_id = _merged_store(tmp_path)
    stamp = datetime(2026, 12, 15, tzinfo=UTC)
    store.apply_transcript(account, Transcript(None, (msg("1", 1),)))
    store.save_conversations(account, (ConversationSummary(main_id, "Main", stamp),))

    store.remember_primary(account, main_id)

    assert store.conversations(account, 10) == [
        ConversationSummary(None, "Main", stamp)
    ]
