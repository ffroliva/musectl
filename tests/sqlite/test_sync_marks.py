import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from musectl.adapters.sqlite import CacheStore
from musectl.domain.conversation import ConversationId, SyncMark

WHEN = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def test_marks_record_the_listed_time_per_chat(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.mark_synced("a", None, WHEN)
    store.mark_synced("a", ConversationId("s-2"), None)
    store.mark_synced("b", ConversationId("s-3"), WHEN)
    assert store.sync_marks("a") == {
        None: SyncMark(WHEN),
        ConversationId("s-2"): SyncMark(None),
    }


def test_a_failure_is_marked_and_a_later_sync_clears_it(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    chat = ConversationId("s-2")
    store.mark_failed("a", chat)
    assert store.sync_marks("a") == {chat: SyncMark(None, failed=True)}
    store.mark_synced("a", chat, WHEN)
    store.mark_failed("a", chat)
    assert store.sync_marks("a") == {chat: SyncMark(WHEN, failed=True)}
    store.mark_synced("a", chat, WHEN)
    assert store.sync_marks("a") == {chat: SyncMark(WHEN)}


def test_a_cache_file_without_the_columns_gains_them(tmp_path):
    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    store.save_conversations("a", [])
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("ALTER TABLE chat_cursors DROP COLUMN synced_updated_at")
        db.execute("ALTER TABLE chat_cursors DROP COLUMN sync_failed")
        db.execute("ALTER TABLE chat_cursors DROP COLUMN synced_policy")
        db.execute(
            "INSERT INTO chat_cursors(account_key,conversation_id) VALUES('a','s-1')"
        )
    assert store.sync_marks("a") == {}  # a cursor without a mark is not a sync mark
    store.mark_synced("a", ConversationId("s-1"), WHEN)
    assert store.sync_marks("a") == {ConversationId("s-1"): SyncMark(WHEN)}


def test_a_legacy_mark_without_policy_is_ignored(tmp_path):
    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    store.mark_synced("a", ConversationId("s-1"), WHEN)
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("ALTER TABLE chat_cursors DROP COLUMN synced_policy")
    assert store.sync_marks("a") == {}


def test_purge_forgets_the_marks(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.mark_synced("a", None, WHEN)
    store.mark_failed("a", ConversationId("s-2"))
    store.purge("a")
    assert store.sync_marks("a") == {}


def test_marks_from_another_policy_are_ignored(tmp_path):
    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    redacted = CacheStore(path, "redacted")
    chat = ConversationId("s-2")

    store.mark_synced("a", chat, WHEN)
    assert store.sync_marks("a") == {chat: SyncMark(WHEN)}
    assert redacted.sync_marks("a") == {}

    store.mark_failed("a", chat)
    assert store.sync_marks("a") == {chat: SyncMark(WHEN, failed=True)}
    assert redacted.sync_marks("a") == {chat: SyncMark(None, failed=True)}
