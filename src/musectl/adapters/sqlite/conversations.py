"""Conversation and transcript cache operations."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from musectl.adapters.history_sqlite import history_policy
from musectl.adapters.sqlite.db import (
    OPTIMIZE_SEARCH_INDEX,
    checkpoint,
    checkpoint_vacuum,
    connect,
    has_search_index,
)
from musectl.adapters.sqlite.feed import FeedStore
from musectl.domain.conversation import (
    MAIN_CHAT_KEY,
    ConversationId,
    ConversationSummary,
    Cursor,
    MediaLink,
    Message,
    MessageRole,
    SyncMark,
    Transcript,
    transcript_cursor,
)
from musectl.domain.problem import MuseProblem, invalid_input, unexpected
from musectl.domain.search import ChatScope, SearchHit, SearchQuery


def account_key(stable_account_id: str) -> str:
    return hashlib.sha256(stable_account_id.encode()).hexdigest()


def _cid(value):
    return value.value if value is not None else MAIN_CHAT_KEY


# meta key holding the main chat's conversation id for one account, as the list marks it.
_PRIMARY = "primary:"


def _scope(db, account_key, conversation):
    """The storage key of ``conversation``: the main chat's id is stored as the main chat."""
    cid = _cid(conversation)
    if (
        cid
        and db.execute(
            "SELECT 1 FROM meta WHERE key=? AND value=?", (_PRIMARY + account_key, cid)
        ).fetchone()
    ):
        return MAIN_CHAT_KEY
    return cid


def _move(db, account_key, source, target):
    """Move one conversation's cached rows to another key; rows already at the target win."""
    where = (target, account_key, source)
    db.execute(
        # A copy at the target gives way to a finished one, or to one Muse still returns.
        "INSERT INTO messages(account_key,conversation_id,message_id,turn_id,role,content,media_json,event_seq,complete,created_at,removed_upstream_at) SELECT account_key,?,message_id,turn_id,role,content,media_json,event_seq,complete,created_at,removed_upstream_at FROM messages WHERE account_key=? AND conversation_id=? AND 1 ON CONFLICT(account_key,conversation_id,message_id) DO UPDATE SET turn_id=excluded.turn_id,role=excluded.role,content=excluded.content,media_json=excluded.media_json,event_seq=excluded.event_seq,complete=excluded.complete,created_at=excluded.created_at,removed_upstream_at=excluded.removed_upstream_at WHERE excluded.complete>messages.complete OR (excluded.complete=messages.complete AND messages.removed_upstream_at IS NOT NULL AND excluded.removed_upstream_at IS NULL)",
        where,
    )
    db.execute(
        "INSERT INTO chat_cursors(account_key,conversation_id,last_event_seq,last_message_id,updated_at) SELECT account_key,?,last_event_seq,last_message_id,updated_at FROM chat_cursors WHERE account_key=? AND conversation_id=? AND 1 ON CONFLICT(account_key,conversation_id) DO UPDATE SET last_event_seq=MAX(last_event_seq,excluded.last_event_seq),last_message_id=CASE WHEN excluded.last_event_seq>last_event_seq THEN excluded.last_message_id ELSE last_message_id END",
        where,
    )
    db.execute(
        "INSERT INTO conversations(account_key,conversation_id,title,updated_at) SELECT account_key,?,title,updated_at FROM conversations WHERE account_key=? AND conversation_id=? AND 1 ON CONFLICT(account_key,conversation_id) DO UPDATE SET title=COALESCE(conversations.title,excluded.title),updated_at=COALESCE(conversations.updated_at,excluded.updated_at)",
        where,
    )
    db.execute(
        "UPDATE run_links SET conversation_id=? WHERE account_key=? AND conversation_id=?",
        where,
    )
    if _drop(
        db, account_key, source
    ):  # merges the dropped words out of the index pages
        db.execute(
            "INSERT OR REPLACE INTO meta(key,value) VALUES(?,'1')",
            (_COMPACTION_PENDING,),
        )


def _drop(db, account_key, conversation) -> bool:
    """Delete one key's cached rows and index entries; whether message text was among them."""
    old = (account_key, conversation)
    if has_search_index(db):  # the text must not stay in the index
        db.execute(
            "DELETE FROM messages_fts WHERE rowid IN (SELECT id FROM search_keys WHERE account_key=? AND conversation_id=?)",
            old,
        )
        db.execute(
            "DELETE FROM search_keys WHERE account_key=? AND conversation_id=?", old
        )
    db.execute(
        "DELETE FROM chat_cursors WHERE account_key=? AND conversation_id=?", old
    )
    db.execute(
        "DELETE FROM conversations WHERE account_key=? AND conversation_id=?", old
    )
    return bool(
        db.execute(
            "DELETE FROM messages WHERE account_key=? AND conversation_id=?", old
        ).rowcount
    )


def _set_primary(db, account_key, conversation: ConversationId) -> None:
    key = _PRIMARY + account_key
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if row is not None and row[0] != conversation.value:
        _move(db, account_key, MAIN_CHAT_KEY, row[0])
    _move(db, account_key, conversation.value, MAIN_CHAT_KEY)
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, conversation.value)
    )


def _date(value):
    return value.isoformat() if value else None


def _parse_date(value):
    return datetime.fromisoformat(value) if value else None


_COMPACTION_PENDING = "search_compaction_pending"


class CacheStore:
    def __init__(self, path: Path, policy: str | None = None):
        self.path, self.policy = (
            path,
            policy if policy is not None else history_policy(),
        )

    @classmethod
    def in_home(cls, home: Path):
        return cls(home / "cache.db")

    def _check(self, read=False):
        if self.policy not in ("store", "redacted", "off"):
            raise invalid_input("MUSECTL_HISTORY must be store, redacted, or off")
        if read and self.policy == "off":
            raise invalid_input("the local cache is off (MUSECTL_HISTORY=off)")

    def save_conversations(
        self, account_key, items: Sequence[ConversationSummary]
    ) -> None:
        self._check()
        if self.policy == "off":
            return
        with connect(self.path) as db:
            for item in items:
                db.execute(
                    "INSERT INTO conversations(account_key,conversation_id,title,updated_at,removed_upstream_at) VALUES(?,?,?,?,NULL) ON CONFLICT(account_key,conversation_id) DO UPDATE SET title=excluded.title,updated_at=excluded.updated_at,removed_upstream_at=NULL",
                    (
                        account_key,
                        _scope(db, account_key, item.id),
                        item.title if self.policy == "store" else None,
                        _date(item.updated_at),
                    ),
                )

    def conversations(self, account_key, limit: int):
        self._check(True)
        with connect(self.path) as db:
            return [
                ConversationSummary(
                    None if row[0] == "" else ConversationId.parse(row[0]),
                    row[1],
                    _parse_date(row[2]),
                )
                for row in db.execute(
                    "SELECT conversation_id,title,updated_at FROM conversations WHERE account_key=? AND removed_upstream_at IS NULL ORDER BY updated_at DESC LIMIT ?",
                    (account_key, max(0, limit)),
                )
            ]

    def mark_synced(
        self,
        account_key: str,
        conversation: ConversationId | None,
        updated_at: datetime | None,
    ) -> None:
        """Record the listed time ``conversation`` had when it was synced."""
        self._mark(
            "INSERT INTO chat_cursors(account_key,conversation_id,synced_updated_at,sync_failed,synced_policy) VALUES(?,?,?,0,?) ON CONFLICT(account_key,conversation_id) DO UPDATE SET synced_updated_at=excluded.synced_updated_at,sync_failed=0,synced_policy=excluded.synced_policy",
            (account_key, _cid(conversation), _date(updated_at) or "", self.policy),
        )

    def mark_failed(
        self, account_key: str, conversation: ConversationId | None
    ) -> None:
        """Record that syncing ``conversation`` failed; its last sync time stays."""
        self._mark(
            "INSERT INTO chat_cursors(account_key,conversation_id,sync_failed) VALUES(?,?,1) ON CONFLICT(account_key,conversation_id) DO UPDATE SET sync_failed=1",
            (account_key, _cid(conversation)),
        )

    def _mark(self, statement: str, values: tuple[str, ...]) -> None:
        self._check()
        if self.policy == "off":
            return
        with connect(self.path) as db:
            db.execute(statement, values)

    def sync_marks(self, account_key: str) -> dict[ConversationId | None, SyncMark]:
        """What ``chat sync --all`` recorded for each conversation it tried."""
        self._check(True)
        with connect(self.path) as db:
            rows = db.execute(
                "SELECT conversation_id,CASE WHEN synced_policy=? THEN synced_updated_at END,sync_failed FROM chat_cursors WHERE account_key=? AND ((synced_updated_at IS NOT NULL AND synced_policy=?) OR sync_failed=1)",
                (self.policy, account_key, self.policy),
            ).fetchall()
        return {
            (None if cid == MAIN_CHAT_KEY else ConversationId.parse(cid)): SyncMark(
                _parse_date(when), bool(failed)
            )
            for cid, when, failed in rows
        }

    def cursor(self, account_key, conversation):
        self._check(True)
        return self._cursor(account_key, conversation)

    def _cursor(self, account_key, conversation):
        if not self.path.exists():
            return Cursor()
        with connect(self.path) as db:
            return _read_cursor(db, account_key, _scope(db, account_key, conversation))

    def apply_transcript(
        self,
        account_key,
        transcript: Transcript,
        *,
        full: bool = False,
        since: int | None = None,
    ) -> Cursor:
        """Upsert ``transcript``. ``full`` marks cached messages it lacks as removed upstream,
        only those at or after ``since`` (an event_seq) when given: older ones lay outside the window."""
        self._check()
        if self.policy == "off":
            return self._cursor(account_key, transcript.conversation)
        now = datetime.now(UTC).isoformat()
        ids = {m.id for m in transcript.messages}
        with connect(self.path) as db:
            cid = _scope(db, account_key, transcript.conversation)
            if self.policy == "redacted":
                cleared = db.execute(
                    "UPDATE messages SET content=NULL WHERE account_key=? AND conversation_id=? AND content IS NOT NULL",
                    (account_key, cid),
                )
                if cleared.rowcount > 0:
                    db.execute(
                        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,'1')",
                        (_COMPACTION_PENDING,),
                    )
            db.execute(
                "INSERT INTO conversations(account_key,conversation_id) VALUES(?,?) ON CONFLICT DO NOTHING",
                (account_key, cid),
            )
            for m in transcript.messages:
                media = [{"kind": x.kind, "source": x.source} for x in m.media]
                db.execute(
                    "INSERT INTO messages(account_key,conversation_id,message_id,role,content,media_json,event_seq,complete,created_at,removed_upstream_at) VALUES(?,?,?,?,?,?,?,?,?,NULL) ON CONFLICT(account_key,conversation_id,message_id) DO UPDATE SET role=excluded.role,content=excluded.content,media_json=excluded.media_json,event_seq=excluded.event_seq,complete=excluded.complete,created_at=excluded.created_at,removed_upstream_at=NULL",
                    (
                        account_key,
                        cid,
                        m.id,
                        m.role.value,
                        m.text if self.policy == "store" else None,
                        json.dumps(media),
                        m.event_seq,
                        int(m.complete),
                        _date(m.created_at),
                    ),
                )
            if full:
                _mark_removed_upstream(db, account_key, cid, ids, since, now)
            cursor = transcript_cursor(transcript)
            boundary, last = cursor.event_seq, cursor.last_message_id
            db.execute(
                "INSERT INTO chat_cursors(account_key,conversation_id,last_event_seq,last_message_id,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(account_key,conversation_id) DO UPDATE SET last_event_seq=MAX(last_event_seq,excluded.last_event_seq),last_message_id=CASE WHEN excluded.last_event_seq>=last_event_seq THEN excluded.last_message_id ELSE last_message_id END,updated_at=excluded.updated_at",
                (account_key, cid, boundary, last, now),
            )
            db.execute(
                "UPDATE chat_cursors SET synced_updated_at=NULL WHERE account_key=? AND conversation_id=? AND synced_policy IS NOT ?",
                (account_key, cid, self.policy),
            )
            stored = _read_cursor(db, account_key, cid)
        return stored

    def compact_search_index(self) -> None:
        """Merge dropped words out of the search index and flush the cache log."""
        self._check()
        if self.policy == "off" or not self.path.exists():
            return
        with connect(self.path) as db:
            pending = (
                db.execute(
                    "SELECT 1 FROM meta WHERE key=?", (_COMPACTION_PENDING,)
                ).fetchone()
                is not None
            )
            if pending:
                if has_search_index(db):
                    db.execute(OPTIMIZE_SEARCH_INDEX)
                db.execute("DELETE FROM meta WHERE key=?", (_COMPACTION_PENDING,))
        if pending:
            checkpoint(self.path)

    def transcript(self, account_key, conversation, limit: int):
        self._check(True)
        with connect(self.path) as db:
            rows = db.execute(
                "SELECT * FROM (SELECT message_id,role,content,media_json,created_at,complete,event_seq FROM messages WHERE account_key=? AND conversation_id=? AND removed_upstream_at IS NULL ORDER BY event_seq IS NULL DESC,event_seq DESC,created_at DESC LIMIT ?) ORDER BY event_seq IS NULL,event_seq,created_at",
                (account_key, _scope(db, account_key, conversation), max(0, limit)),
            ).fetchall()
            messages = tuple(
                Message(
                    i,
                    MessageRole(role),
                    content or "",
                    tuple(MediaLink(x["kind"], x["source"]) for x in json.loads(media)),
                    _parse_date(created),
                    bool(complete),
                    seq,
                )
                for i, role, content, media, created, complete, seq in rows
            )
            return Transcript(conversation, messages)

    def link_run(
        self, run_id, account_key, conversation, baseline_message_id, message_id, engine
    ):
        self._check()
        if self.policy == "off":
            return
        with connect(self.path) as db:
            db.execute(
                "INSERT OR REPLACE INTO run_links VALUES(?,?,?,?,?,?)",
                (
                    run_id,
                    account_key,
                    _cid(conversation),
                    baseline_message_id,
                    message_id,
                    engine,
                ),
            )

    def run_link(self, run_id):
        self._check(True)
        with connect(self.path) as db:
            row = db.execute(
                "SELECT run_id,account_key,conversation_id,baseline_message_id,message_id,engine FROM run_links WHERE run_id=?",
                (run_id,),
            ).fetchone()
            return RunLink(*row) if row else None

    def search(
        self, account_key, query: SearchQuery, limit: int, conversation: ChatScope
    ) -> list[SearchHit]:
        self._check(True)
        with connect(self.path) as db:
            scope = None
            if conversation is not None:
                scope = (
                    MAIN_CHAT_KEY
                    if conversation == "main"
                    else _scope(db, account_key, conversation)
                )
            if not has_search_index(db):
                raise unexpected("this Python's SQLite has no FTS5")
            rows = _match(db, query.fts(), (account_key, scope, scope, max(0, limit)))
        return [
            SearchHit(
                cid or None,
                title,
                mid,
                MessageRole(role),
                _parse_date(created),
                snippet,
                tuple(x["kind"] for x in json.loads(media)),
                bool(removed),
            )
            for cid, title, mid, role, created, snippet, media, removed in rows
        ]

    def cached_chats(self, account_key) -> int:
        """How many conversations have messages cached for ``account_key``."""
        self._check(True)
        with connect(self.path) as db:
            return db.execute(
                "SELECT COUNT(DISTINCT conversation_id) FROM messages WHERE account_key=?",
                (account_key,),
            ).fetchone()[0]

    def remember_primary(self, account_key, conversation: ConversationId) -> None:
        """Record the main chat's id, and move what was cached under that id to the main chat.

        When the main chat changes, what the main chat key held moves back under the old id first.
        """
        self._check()
        if self.policy == "off":
            return
        with connect(self.path) as db:
            _set_primary(db, account_key, conversation)

    def holds(self, account_key, conversation: ConversationId) -> bool:
        """Whether anything of a side chat is cached, whatever the history policy.

        One that was the main chat until now is still stored as the main chat.
        """
        if not self.path.exists():
            return False
        with connect(self.path) as db:
            keys = (conversation.value, _scope(db, account_key, conversation))
            return any(
                db.execute(
                    f"SELECT 1 FROM {table} WHERE account_key=? AND conversation_id IN (?,?)",  # noqa: S608
                    (account_key, *keys),
                ).fetchone()
                for table in ("messages", "conversations", "chat_cursors", "run_links")
            )

    def forget(
        self, account_key, conversation: ConversationId, main: ConversationId
    ) -> None:
        """Delete what is cached of a chat other than ``main``, whatever the history policy."""
        if not self.path.exists():
            return
        with connect(self.path) as db:
            _set_primary(db, account_key, main)  # gives a former main chat its own key
            _drop(db, account_key, conversation.value)
            db.execute(
                "DELETE FROM run_links WHERE account_key=? AND conversation_id=?",
                (account_key, conversation.value),
            )
            if has_search_index(db):
                db.execute(OPTIMIZE_SEARCH_INDEX)
            db.execute("DELETE FROM meta WHERE key=?", (_COMPACTION_PENDING,))
        with suppress(
            sqlite3.Error
        ):  # the rows are gone; emptying the log is best effort
            checkpoint(self.path)

    def remember_account_key(self, account_key):
        self._check()
        if self.policy == "off":
            return
        with connect(self.path) as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES('account_key',?)",
                (account_key,),
            )

    def last_account_key(self):
        self._check(True)
        if not self.path.exists():
            return None
        with connect(self.path) as db:
            row = db.execute(
                "SELECT value FROM meta WHERE key='account_key'"
            ).fetchone()
            return row[0] if row else None

    def save_feed(self, account_key, items):
        self._check()
        if self.policy == "off":
            return 0, 0
        return FeedStore(self.path, self.policy).save_feed(account_key, items)

    def feed(self, account_key, since, limit):
        self._check(True)
        return FeedStore(self.path, self.policy).feed(account_key, since, limit)

    def purge(self, account_key: str | None = None):
        if not self.path.exists():
            return
        try:
            self._purge(account_key)
        except MuseProblem as error:
            # A damaged cache holds nothing worth keeping; a busy one belongs to another process.
            if not error.problem.type.endswith("#invalid-input"):
                raise
            for suffix in ("", "-wal", "-shm"):
                Path(f"{self.path}{suffix}").unlink(missing_ok=True)

    def _purge(self, account_key: str | None):
        with connect(self.path) as db:
            statements = (
                "DELETE FROM conversations",
                "DELETE FROM messages",
                "DELETE FROM chat_cursors",
                "DELETE FROM run_links",
                "DELETE FROM meta",
                "DELETE FROM feed_items",
            )
            scoped = (
                "DELETE FROM conversations WHERE account_key=?",
                "DELETE FROM messages WHERE account_key=?",
                "DELETE FROM chat_cursors WHERE account_key=?",
                "DELETE FROM run_links WHERE account_key=?",
                "DELETE FROM meta WHERE value=?1 OR key='primary:'||?1",
                "DELETE FROM feed_items WHERE account_key=?",
            )
            indexed = has_search_index(db)
            if indexed:
                statements += ("DELETE FROM messages_fts", "DELETE FROM search_keys")
                scoped += (
                    "DELETE FROM messages_fts WHERE rowid IN (SELECT id FROM search_keys WHERE account_key=?)",
                    "DELETE FROM search_keys WHERE account_key=?",
                )
            for statement in statements if account_key is None else scoped:
                db.execute(statement) if account_key is None else db.execute(
                    statement, (account_key,)
                )
            if indexed:
                db.execute(OPTIMIZE_SEARCH_INDEX)
            db.execute("DELETE FROM meta WHERE key=?", (_COMPACTION_PENDING,))
        with suppress(
            sqlite3.Error
        ):  # the rows are already gone; shrinking the file is best effort
            checkpoint_vacuum(self.path)


@dataclass(frozen=True)
class RunLink:
    run_id: str
    account_key: str
    conversation_id: str
    baseline_message_id: str | None
    message_id: str | None
    engine: str


_SEARCH = "SELECT m.conversation_id,c.title,m.message_id,m.role,m.created_at,snippet(messages_fts,0,'[',']','…',12),m.media_json,m.removed_upstream_at IS NOT NULL FROM messages_fts JOIN messages m ON m.account_key=messages_fts.account_key AND m.conversation_id=messages_fts.conversation_id AND m.message_id=messages_fts.message_id LEFT JOIN conversations c ON c.account_key=m.account_key AND c.conversation_id=m.conversation_id WHERE messages_fts MATCH ? AND messages_fts.account_key=? AND (? IS NULL OR messages_fts.conversation_id=?) ORDER BY bm25(messages_fts) LIMIT ?"


def _match(db, fts: str, params: tuple[object, ...]) -> list[tuple]:
    if not fts:  # only punctuation: no word to look for
        return []
    try:
        return db.execute(_SEARCH, (fts, *params)).fetchall()
    except sqlite3.OperationalError:
        raise invalid_input("the search text could not be used") from None


def _mark_removed_upstream(db, account_key, cid, ids, since, now) -> None:
    """Mark cached messages absent from ``ids`` (at or after ``since``) as removed upstream."""
    rows = db.execute(
        "SELECT message_id,event_seq FROM messages WHERE account_key=? AND conversation_id=?",
        (account_key, cid),
    ).fetchall()
    for mid, seq in rows:
        if mid not in ids and (since is None or seq is None or seq >= since):
            db.execute(
                "UPDATE messages SET removed_upstream_at=? WHERE account_key=? AND conversation_id=? AND message_id=?",
                (now, account_key, cid, mid),
            )


def _read_cursor(db, account_key, cid) -> Cursor:
    row = db.execute(
        "SELECT last_event_seq,last_message_id FROM chat_cursors WHERE account_key=? AND conversation_id=?",
        (account_key, cid),
    ).fetchone()
    return Cursor() if row is None else Cursor(int(row[0]), row[1])
