import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from musectl.adapters.sqlite import CacheStore, account_key
from musectl.adapters.sqlite import conversations as cache_conversations
from musectl.adapters.sqlite.db import connect
from musectl.domain.conversation import (
    ConversationId,
    ConversationSummary,
    Message,
    MessageRole,
    Transcript,
)
from musectl.domain.problem import MuseProblem


def message(mid, seq, *, complete=True, content=None):
    return Message(
        mid,
        MessageRole.ASSISTANT,
        content or f"text {mid}",
        (),
        datetime.now(UTC),
        complete,
        seq,
    )


def test_two_openers_migrate_once(tmp_path):
    path = tmp_path / "cache.db"

    def open_and_check(_):
        with connect(path) as db:
            return db.execute("PRAGMA user_version").fetchone()[0], db.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(open_and_check, range(2))) == [(1, 4), (1, 4)]


def test_newer_schema_is_refused(tmp_path):
    path = tmp_path / "cache.db"
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=2")
    with (
        pytest.raises(MuseProblem, match="newer than supported version 1"),
        connect(path),
    ):
        pass


def test_cli_import_does_not_load_cache_or_sqlite(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import musectl.cli, sys; print('musectl.adapters.sqlite' in sys.modules, 'sqlite3' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "False False"


def test_account_isolation_and_store_policy(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    chat = ConversationId.parse("chat")
    a, b = account_key("a"), account_key("b")
    store.apply_transcript(a, Transcript(chat, (message("a1", 1, content="visible"),)))
    assert [m.id for m in store.transcript(a, chat, 10).messages] == ["a1"]
    assert store.transcript(b, chat, 10).messages == ()


def test_redacted_policy_removes_title_and_content(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "redacted")
    account, chat = account_key("a"), ConversationId.parse("chat")
    store.save_conversations(
        account, (ConversationSummary(chat, "secret title", None),)
    )
    store.apply_transcript(
        account, Transcript(chat, (message("m", 1, content="secret body"),))
    )
    assert store.conversations(account, 10)[0].title is None
    assert store.transcript(account, chat, 10).messages[0].text == ""


def test_store_policy_preserves_content_and_strips_media_query(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account, chat = account_key("a"), ConversationId.parse("chat")
    msg = Message(
        "m",
        MessageRole.USER,
        "body",
        (
            __import__("musectl.domain.conversation", fromlist=["MediaLink"]).MediaLink(
                "image", "https://example.test/x?sig=private"
            ),
        ),
        None,
        True,
        1,
    )
    store.apply_transcript(account, Transcript(chat, (msg,)))
    saved = store.transcript(account, chat, 10).messages[0]
    assert saved.text == "body"
    assert saved.media[0].source == "https://example.test/x"


def test_off_policy_rejects_reads_and_ignores_writes(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "off")
    account, chat = account_key("a"), ConversationId.parse("chat")
    store.save_conversations(account, (ConversationSummary(chat, "secret", None),))
    assert (
        store.apply_transcript(account, Transcript(chat, (message("m", 1),))).stream_seq
        == 0
    )
    assert not store.path.exists()
    with pytest.raises(MuseProblem, match="the local cache is off"):
        store.transcript(account, chat, 10)


def test_cursor_is_monotonic_across_older_transcript(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account, chat = account_key("a"), ConversationId.parse("chat")
    assert (
        store.apply_transcript(
            account, Transcript(chat, (message("new", 10),))
        ).stream_seq
        == 10
    )
    assert (
        store.apply_transcript(
            account, Transcript(chat, (message("old", 4),))
        ).stream_seq
        == 10
    )


def test_incomplete_trailing_message_holds_cursor(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account, chat = account_key("a"), ConversationId.parse("chat")
    cursor = store.apply_transcript(
        account,
        Transcript(
            chat,
            (
                message("done", 5),
                message("partial", 6, complete=False),
                message("later", 7),
            ),
        ),
    )
    assert (cursor.stream_seq, cursor.last_message_id) == (5, "done")


def test_full_reconcile_marks_removed_and_preserves_cursor(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account, chat = account_key("a"), ConversationId.parse("chat")
    store.apply_transcript(
        account, Transcript(chat, (message("keep", 8), message("gone", 9)))
    )
    cursor = store.apply_transcript(
        account, Transcript(chat, (message("keep", 8),)), full=True
    )
    assert (cursor.stream_seq, cursor.last_message_id) == (9, "gone")
    assert [m.id for m in store.transcript(account, chat, 10).messages] == ["keep"]


def test_main_chat_is_empty_storage_key(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.apply_transcript(account_key("a"), Transcript(None, (message("m", 1),)))
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT conversation_id FROM messages").fetchone()[0] == ""


def test_purge_removes_rows_and_truncates_wal(tmp_path, monkeypatch):
    store = CacheStore(tmp_path / "cache.db", "store")
    account, chat = account_key("a"), ConversationId.parse("chat")
    store.apply_transcript(account, Transcript(chat, (message("m", 1),)))
    calls = []
    checkpoint = cache_conversations.checkpoint_vacuum
    monkeypatch.setattr(
        cache_conversations,
        "checkpoint_vacuum",
        lambda path: (calls.append(path), checkpoint(path)),
    )
    observer = sqlite3.connect(store.path, isolation_level=None)
    try:
        store.purge()
        wal = Path(str(store.path) + "-wal")
        assert not wal.exists() or wal.stat().st_size == 0
        assert calls == [store.path]
    finally:
        observer.close()
    with sqlite3.connect(store.path) as db:
        counts = (
            db.execute("SELECT count(*) FROM conversations").fetchone()[0],
            db.execute("SELECT count(*) FROM messages").fetchone()[0],
            db.execute("SELECT count(*) FROM chat_cursors").fetchone()[0],
            db.execute("SELECT count(*) FROM run_links").fetchone()[0],
        )
        assert counts == (0, 0, 0, 0)


def test_applying_same_transcript_twice_is_idempotent(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    account, chat = account_key("a"), ConversationId.parse("chat")
    transcript = Transcript(chat, (message("m", 1),))
    store.apply_transcript(account, transcript)
    store.apply_transcript(account, transcript)
    assert store.transcript(account, chat, 10).messages == transcript.messages
