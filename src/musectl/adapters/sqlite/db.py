"""SQLite connection and schema management for the conversation cache."""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from musectl.domain.problem import invalid_input, unexpected

SCHEMA = (
    """CREATE TABLE conversations(account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, title TEXT, updated_at TEXT, removed_upstream_at TEXT, PRIMARY KEY(account_key, conversation_id));
CREATE TABLE messages(account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, message_id TEXT NOT NULL, turn_id TEXT, role TEXT NOT NULL, content TEXT, media_json TEXT NOT NULL, event_seq INTEGER, complete INTEGER NOT NULL, created_at TEXT, removed_upstream_at TEXT, PRIMARY KEY(account_key, conversation_id, message_id));
CREATE TABLE chat_cursors(account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, last_event_seq INTEGER NOT NULL DEFAULT 0, last_message_id TEXT, updated_at TEXT, PRIMARY KEY(account_key, conversation_id));
CREATE TABLE run_links(run_id TEXT PRIMARY KEY, account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, baseline_message_id TEXT, message_id TEXT, engine TEXT NOT NULL);""",
)


@contextmanager
def _open(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
    if os.name == "posix":
        os.chmod(path, 0o600)
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                db.execute("PRAGMA journal_mode=WAL")
                break
            except sqlite3.OperationalError as error:
                if "locked" not in str(error).lower() or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise unexpected(
                    f"cache database schema version {version} is newer than supported version 1"
                )
            if version == 0:
                for statement in SCHEMA[0].split(";\n"):
                    db.execute(statement)
                db.execute("PRAGMA user_version=1")
            # Added after version 1 shipped to branches: created on demand, not versioned.
            db.execute(
                "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    finally:
        db.close()


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """``_open``, with a damaged or locked database reported as an input problem."""
    try:
        with _open(path) as db:
            yield db
    except sqlite3.Error:
        raise invalid_input(
            "the cache database could not be used; delete it to start afresh"
        ) from None


def checkpoint_vacuum(path: Path) -> None:
    """Truncate deleted cache pages, then reclaim the database file."""
    with closing(sqlite3.connect(path, isolation_level=None, timeout=5)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
