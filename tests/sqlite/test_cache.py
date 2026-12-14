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
    assert store.apply_transcript(account, transcript).stream_seq == 1
    assert store.transcript(account, chat, 10).messages == transcript.messages
    store.apply_transcript(account, Transcript(chat, (msg("1", 1),)), full=True)
    assert store.cursor(account, chat).stream_seq == 1
    assert store.transcript(account_key("two"), chat, 10).messages == ()
    store.purge(account)


def test_off_and_redacted(tmp_path):
    account = account_key("one")
    chat = ConversationId.parse("chat")
    with pytest.raises(MuseProblem, match="cache is off"):
        CacheStore(tmp_path / "off.db", "off").cursor(account, chat)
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
    assert cursor.stream_seq == 0
    assert not store.path.exists()
