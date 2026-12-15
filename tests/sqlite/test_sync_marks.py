import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from musectl.adapters.sqlite import CacheStore
from musectl.domain.conversation import ConversationId

WHEN = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def test_marks_record_the_listed_time_per_chat(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.mark_synced("a", None, WHEN)
    store.mark_synced("a", ConversationId("s-2"), None)
    store.mark_synced("b", ConversationId("s-3"), WHEN)
    assert store.synced_updates("a") == {None: WHEN, ConversationId("s-2"): None}


def test_a_cache_file_without_the_column_gains_it(tmp_path):
    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    store.save_conversations("a", [])
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("ALTER TABLE chat_cursors DROP COLUMN synced_updated_at")
        db.execute(
            "INSERT INTO chat_cursors(account_key,conversation_id) VALUES('a','s-1')"
        )
    assert store.synced_updates("a") == {}  # a cursor without a mark is not fresh
    store.mark_synced("a", ConversationId("s-1"), WHEN)
    assert store.synced_updates("a") == {ConversationId("s-1"): WHEN}


def test_purge_forgets_the_marks(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.mark_synced("a", None, WHEN)
    store.purge("a")
    assert store.synced_updates("a") == {}
