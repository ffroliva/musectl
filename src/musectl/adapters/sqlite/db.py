"""SQLite connection and schema management for the conversation cache."""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from musectl.domain.problem import busy, invalid_input, unexpected

SCHEMA = (
    """CREATE TABLE conversations(account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, title TEXT, updated_at TEXT, removed_upstream_at TEXT, PRIMARY KEY(account_key, conversation_id));
CREATE TABLE messages(account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, message_id TEXT NOT NULL, turn_id TEXT, role TEXT NOT NULL, content TEXT, media_json TEXT NOT NULL, event_seq INTEGER, complete INTEGER NOT NULL, created_at TEXT, removed_upstream_at TEXT, PRIMARY KEY(account_key, conversation_id, message_id));
CREATE TABLE chat_cursors(account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, last_event_seq INTEGER NOT NULL DEFAULT 0, last_message_id TEXT, updated_at TEXT, PRIMARY KEY(account_key, conversation_id));
CREATE TABLE run_links(run_id TEXT PRIMARY KEY, account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, baseline_message_id TEXT, message_id TEXT, engine TEXT NOT NULL);""",
)

# Version 2: a full-text index over message text. ``search_keys`` gives each message a stable
# index rowid (an INTEGER PRIMARY KEY, which VACUUM keeps), so the triggers replace one index row
# by rowid instead of scanning the index for its key columns. Rows deleted from ``messages`` leave
# index rows that the search join drops; purge clears both tables in one statement each.
_REPLACE_INDEX_ROW = (
    "DELETE FROM messages_fts WHERE rowid=(SELECT id FROM search_keys WHERE account_key=new.account_key AND conversation_id=new.conversation_id AND message_id=new.message_id); "
    "INSERT INTO messages_fts(rowid,content,account_key,conversation_id,message_id) SELECT id,new.content,new.account_key,new.conversation_id,new.message_id FROM search_keys WHERE account_key=new.account_key AND conversation_id=new.conversation_id AND message_id=new.message_id;"
)
SEARCH_INDEX = (
    # Left over when a version 2 cache was opened without FTS5 and fell back to version 1.
    "DROP TABLE IF EXISTS messages_fts",
    "DROP TABLE IF EXISTS search_keys",
    "CREATE VIRTUAL TABLE messages_fts USING fts5(content, account_key UNINDEXED, conversation_id UNINDEXED, message_id UNINDEXED, tokenize='unicode61 remove_diacritics 2')",
    "CREATE TABLE search_keys(id INTEGER PRIMARY KEY, account_key TEXT NOT NULL, conversation_id TEXT NOT NULL, message_id TEXT NOT NULL, UNIQUE(account_key, conversation_id, message_id))",
    "CREATE TRIGGER messages_fts_insert AFTER INSERT ON messages BEGIN INSERT OR IGNORE INTO search_keys(account_key,conversation_id,message_id) VALUES(new.account_key,new.conversation_id,new.message_id); "
    + _REPLACE_INDEX_ROW
    + " END",
    "CREATE TRIGGER messages_fts_update AFTER UPDATE OF content ON messages WHEN old.content IS NOT new.content BEGIN "
    + _REPLACE_INDEX_ROW
    + " END",
    "INSERT INTO search_keys(account_key,conversation_id,message_id) SELECT account_key,conversation_id,message_id FROM messages",
    "INSERT INTO messages_fts(rowid,content,account_key,conversation_id,message_id) SELECT k.id,m.content,m.account_key,m.conversation_id,m.message_id FROM messages m JOIN search_keys k USING(account_key,conversation_id,message_id)",
)
SCHEMA_VERSION = 2
_TRIGGERS = ("messages_fts_insert", "messages_fts_update")
# Every table behind the index; its words are in all but ``_config``.
_SHADOWS = ("data", "idx", "content", "docsize", "config")
# Merges the index so that the words of deleted rows leave its pages, which VACUUM then frees.
OPTIMIZE_SEARCH_INDEX = "INSERT INTO messages_fts(messages_fts) VALUES('optimize')"

_SYNC_MARK_COLUMNS = (
    (
        "synced_updated_at",
        "ALTER TABLE chat_cursors ADD COLUMN synced_updated_at TEXT",
    ),
    (
        "sync_failed",
        "ALTER TABLE chat_cursors ADD COLUMN sync_failed INTEGER NOT NULL DEFAULT 0",
    ),
    (
        "synced_policy",
        "ALTER TABLE chat_cursors ADD COLUMN synced_policy TEXT",
    ),
)
_UNUSABLE = "the cache database could not be used; delete it to start afresh"


def _create_file(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
    if os.name == "posix":
        os.chmod(path, 0o600)


def _enable_wal(db: sqlite3.Connection) -> None:
    deadline = time.monotonic() + 5
    while True:
        try:
            db.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as error:
            if "locked" not in str(error).lower() or time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


@contextmanager
def _transaction(db: sqlite3.Connection) -> Iterator[None]:
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def _migrate(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise unexpected(
            f"cache database schema version {version} is newer than supported version {SCHEMA_VERSION}"
        )
    if version == 0:
        for statement in SCHEMA[0].split(";\n"):
            db.execute(statement)
        db.execute("PRAGMA user_version=1")
    # Added after version 1 shipped to branches: created on demand, not versioned.
    db.execute(
        "CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS feed_items(account_key TEXT NOT NULL,item_id TEXT NOT NULL,kind TEXT NOT NULL,title TEXT,text TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT,media_json TEXT NOT NULL,PRIMARY KEY(account_key,item_id))"
    )
    # What `chat sync --all` recorded per conversation; added on demand too.
    columns = {row[1] for row in db.execute("PRAGMA table_info(chat_cursors)")}
    for column, statement in _SYNC_MARK_COLUMNS:
        if column not in columns:
            db.execute(statement)
    if version == SCHEMA_VERSION and not _search_index_usable(db):
        # The triggers would make every message write fail; search waits for FTS5 again.
        for trigger in _TRIGGERS:
            db.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        _drop_search_shadows(db)
        db.execute("PRAGMA user_version=1")
        version = 1
    if version < SCHEMA_VERSION:
        _add_search_index(db)


def _drop_search_shadows(db: sqlite3.Connection) -> None:
    """Remove an unusable index: its plain tables, which hold the words, and its schema entry.

    Without FTS5, ``DROP TABLE messages_fts`` fails, and SQLite 3.45 cannot drop it later either
    once its tables are gone; the entry is removed from the schema instead.
    """
    for suffix in _SHADOWS:
        db.execute(f"DROP TABLE IF EXISTS messages_fts_{suffix}")
    db.execute("DROP TABLE IF EXISTS search_keys")
    db.execute("PRAGMA writable_schema=ON")
    try:
        db.execute(
            "DELETE FROM sqlite_master WHERE type='table' AND name='messages_fts'"
        )
    finally:
        db.execute("PRAGMA writable_schema=OFF")


def _search_index_usable(db: sqlite3.Connection) -> bool:
    try:
        db.execute("SELECT 1 FROM messages_fts LIMIT 0")
    except sqlite3.OperationalError:
        return False
    return True


def _add_search_index(db: sqlite3.Connection) -> None:
    """Move to version 2; if the index cannot be made the cache stays at version 1."""
    db.execute("SAVEPOINT search_index")
    try:
        for statement in SEARCH_INDEX:
            db.execute(statement)
    except sqlite3.OperationalError:
        # No FTS5, or one without these options: everything but search keeps working.
        db.execute("ROLLBACK TO search_index")
        db.execute("RELEASE search_index")
        return
    db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    db.execute("RELEASE search_index")


def has_search_index(db: sqlite3.Connection) -> bool:
    return db.execute("PRAGMA user_version").fetchone()[0] >= SCHEMA_VERSION


@contextmanager
def _open(path: Path) -> Iterator[sqlite3.Connection]:
    _create_file(path)
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    try:
        _enable_wal(db)
        db.execute("PRAGMA temp_store=MEMORY")
        # Deleted message text is overwritten, not left in free pages.
        db.execute("PRAGMA secure_delete=ON")
        db.execute("PRAGMA foreign_keys=ON")
        with _transaction(db):
            _migrate(db)
        with _transaction(db):
            yield db
    finally:
        db.close()


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """``_open``, with a damaged database reported as an input problem and a held one as ``busy``."""
    try:
        with _open(path) as db:
            yield db
    except sqlite3.OperationalError as error:
        text = str(error).lower()
        if "locked" in text or "busy" in text:
            # Another process holds the cache: neither damaged nor ours to delete.
            raise busy("another musectl process is using the local cache") from None
        raise invalid_input(_UNUSABLE) from None
    except sqlite3.Error:
        raise invalid_input(_UNUSABLE) from None


def _truncate_wal(db: sqlite3.Connection) -> bool:
    """Empty the write-ahead log; False while another connection still reads from it.

    The connection's busy timeout already waits for a writer before reporting busy.
    """
    return db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0


def checkpoint(path: Path) -> None:
    """Best-effort attempt to move the log into the database file and empty it."""
    with closing(sqlite3.connect(path, isolation_level=None, timeout=5)) as db:
        _truncate_wal(db)


def checkpoint_vacuum(path: Path) -> None:
    """Truncate deleted cache pages, then reclaim the database file when possible."""
    with closing(sqlite3.connect(path, isolation_level=None, timeout=5)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        if not _truncate_wal(db):
            return
        db.execute("VACUUM")
        _truncate_wal(db)
