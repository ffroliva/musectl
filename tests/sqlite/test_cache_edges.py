import os
import sqlite3
from pathlib import Path

import pytest

from musectl.adapters.sqlite import CacheStore, RunLink, account_key
from musectl.adapters.sqlite import db as cache_db
from musectl.domain.conversation import (
    ConversationId,
    ConversationSummary,
    Cursor,
    Transcript,
)
from musectl.domain.problem import MuseProblem


def test_policy_default_home_and_invalid_policy(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSECTL_HISTORY", "redacted")
    store = CacheStore.in_home(tmp_path)
    assert store.path == tmp_path / "cache.db"
    assert store.policy == "redacted"
    invalid = CacheStore(tmp_path / "invalid.db", "invalid")
    account_key_arg = account_key("a")
    with pytest.raises(MuseProblem, match="MUSECTL_HISTORY must be"):
        invalid.save_conversations(account_key_arg, ())


def test_cursor_on_missing_database_and_empty_timestamps(tmp_path):
    store = CacheStore(tmp_path / "absent.db", "store")
    assert store.cursor(account_key("a"), None) == Cursor()
    store.save_conversations(
        account_key("a"), (ConversationSummary(None, "main", None),)
    )
    summary = store.conversations(account_key("a"), 1)[0]
    assert summary.id is None
    assert summary.updated_at is None


def test_idempotent_transcript_and_account_scoped_purge(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    chat, a, b = ConversationId.parse("chat"), account_key("a"), account_key("b")
    transcript = Transcript(chat, ())
    store.apply_transcript(a, transcript)
    store.apply_transcript(a, transcript)
    store.apply_transcript(b, transcript)
    store.purge(a)
    assert store.conversations(a, 10) == []
    assert store.conversations(b, 10) == [ConversationSummary(chat, None, None)]


def test_run_links_round_trip_and_off_policy(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    chat, account = ConversationId.parse("chat"), account_key("a")
    store.link_run("r", account, chat, None, "m", "engine")
    assert store.run_link("r") == RunLink("r", account, "chat", None, "m", "engine")
    assert store.run_link("missing") is None
    off = CacheStore(tmp_path / "off.db", "off")
    off.link_run("r", account, chat, None, None, "engine")
    off.purge()


def test_migration_retry_for_transient_lock(tmp_path, monkeypatch):
    real_connect = sqlite3.connect
    connection = real_connect(tmp_path / "cache.db", isolation_level=None, timeout=5)

    class ConnectionProxy:
        calls = 0

        def execute(self, sql, *args):
            if sql == "PRAGMA journal_mode=WAL" and self.calls == 0:
                self.calls += 1
                raise sqlite3.OperationalError("database is locked")
            return connection.execute(sql, *args)

        @property
        def in_transaction(self):
            return connection.in_transaction

        def close(self):
            connection.close()

    proxy = ConnectionProxy()
    monkeypatch.setattr(cache_db.sqlite3, "connect", lambda *args, **kwargs: proxy)
    with cache_db.connect(tmp_path / "cache.db"):
        pass
    assert proxy.calls == 1


def test_non_lock_wal_error_becomes_a_problem(tmp_path, monkeypatch):
    class ConnectionProxy:
        def execute(self, *_):
            raise sqlite3.OperationalError("bad pragma")

        def close(self):
            pass

    monkeypatch.setattr(
        cache_db.sqlite3, "connect", lambda *args, **kwargs: ConnectionProxy()
    )
    with (
        pytest.raises(MuseProblem, match="cache database could not be used"),
        cache_db.connect(tmp_path / "cache.db"),
    ):
        pass


def test_database_write_rolls_back_on_error(tmp_path):
    path = tmp_path / "cache.db"
    failure = RuntimeError("rollback")

    def write_then_fail():
        with cache_db.connect(path) as db:
            db.execute(
                "INSERT INTO conversations(account_key,conversation_id) VALUES('a','c')"
            )
            raise failure

    with pytest.raises(RuntimeError):
        write_then_fail()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM conversations").fetchone()[0] == 0


def test_migration_error_without_active_transaction_skips_rollback(
    tmp_path, monkeypatch
):
    with sqlite3.connect(tmp_path / "cache.db") as db:
        db.execute("PRAGMA user_version=3")
    connection = sqlite3.connect(tmp_path / "cache.db", isolation_level=None, timeout=5)

    class ConnectionProxy:
        def execute(self, sql, *args):
            return connection.execute(sql, *args)

        @property
        def in_transaction(self):
            return False

        def close(self):
            connection.close()

    monkeypatch.setattr(
        cache_db.sqlite3, "connect", lambda *args, **kwargs: ConnectionProxy()
    )
    with (
        pytest.raises(MuseProblem, match="newer than supported version 2"),
        cache_db.connect(tmp_path / "cache.db"),
    ):
        pass


def test_database_creation_tolerates_an_existing_file(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    path.touch()
    exists = Path.exists
    monkeypatch.setattr(
        Path, "exists", lambda self: False if self == path else exists(self)
    )
    with cache_db.connect(path):
        pass


def test_write_error_after_manual_commit_skips_rollback(tmp_path):
    failure = RuntimeError("already committed")

    def commit_then_fail():
        with cache_db.connect(tmp_path / "cache.db") as db:
            db.execute("COMMIT")
            raise failure

    with pytest.raises(RuntimeError):
        commit_then_fail()


def test_cache_file_is_private_on_posix(tmp_path):
    if os.name != "posix":
        pytest.skip("POSIX file modes are unavailable")
    store = CacheStore(tmp_path / "cache.db", "store")
    store.remember_account_key(account_key("a"))
    assert store.path.stat().st_mode & 0o777 == 0o600


def test_a_damaged_database_is_a_problem_and_purge_removes_it(tmp_path):
    path = tmp_path / "cache.db"
    path.write_bytes(b"this is not a sqlite database" * 50)
    for suffix in ("-wal", "-shm"):
        (tmp_path / f"cache.db{suffix}").write_bytes(b"x")
    store = CacheStore(path, "store")
    account_key_arg = account_key("a")
    with pytest.raises(MuseProblem, match="cache database could not be used"):
        store.conversations(account_key_arg, 5)
    store.purge()
    assert list(tmp_path.iterdir()) == []
