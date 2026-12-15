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
from musectl.adapters.sqlite.db import checkpoint_vacuum, connect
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
from musectl.domain.problem import MuseProblem, invalid_input


def account_key(stable_account_id: str) -> str:
    return hashlib.sha256(stable_account_id.encode()).hexdigest()


def _cid(value):
    return value.value if value is not None else MAIN_CHAT_KEY


def _date(value):
    return value.isoformat() if value else None


def _parse_date(value):
    return datetime.fromisoformat(value) if value else None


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
                        _cid(item.id),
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
            "INSERT INTO chat_cursors(account_key,conversation_id,synced_updated_at,sync_failed) VALUES(?,?,?,0) ON CONFLICT(account_key,conversation_id) DO UPDATE SET synced_updated_at=excluded.synced_updated_at,sync_failed=0",
            (account_key, _cid(conversation), _date(updated_at) or ""),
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
                "SELECT conversation_id,synced_updated_at,sync_failed FROM chat_cursors WHERE account_key=? AND (synced_updated_at IS NOT NULL OR sync_failed=1)",
                (account_key,),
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
            return _read_cursor(db, account_key, _cid(conversation))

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
        cid = _cid(transcript.conversation)
        if self.policy == "off":
            return self._cursor(account_key, transcript.conversation)
        now = datetime.now(UTC).isoformat()
        ids = {m.id for m in transcript.messages}
        with connect(self.path) as db:
            db.execute(
                "INSERT INTO conversations(account_key,conversation_id) VALUES(?,?) ON CONFLICT DO NOTHING",
                (account_key, cid),
            )
            for m in transcript.messages:
                media = [
                    {"kind": x.kind, "source": x.source.split("?", 1)[0]}
                    for x in m.media
                ]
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
                rows = db.execute(
                    "SELECT message_id,event_seq FROM messages WHERE account_key=? AND conversation_id=?",
                    (account_key, cid),
                ).fetchall()
                for mid, seq in rows:
                    if mid not in ids and (
                        since is None or seq is None or seq >= since
                    ):
                        db.execute(
                            "UPDATE messages SET removed_upstream_at=? WHERE account_key=? AND conversation_id=? AND message_id=?",
                            (now, account_key, cid, mid),
                        )
            cursor = transcript_cursor(transcript)
            boundary, last = cursor.event_seq, cursor.last_message_id
            db.execute(
                "INSERT INTO chat_cursors(account_key,conversation_id,last_event_seq,last_message_id,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(account_key,conversation_id) DO UPDATE SET last_event_seq=MAX(last_event_seq,excluded.last_event_seq),last_message_id=CASE WHEN excluded.last_event_seq>=last_event_seq THEN excluded.last_message_id ELSE last_message_id END,updated_at=excluded.updated_at",
                (account_key, cid, boundary, last, now),
            )
            return _read_cursor(db, account_key, cid)

    def transcript(self, account_key, conversation, limit: int):
        self._check(True)
        with connect(self.path) as db:
            rows = db.execute(
                "SELECT * FROM (SELECT message_id,role,content,media_json,created_at,complete,event_seq FROM messages WHERE account_key=? AND conversation_id=? AND removed_upstream_at IS NULL ORDER BY event_seq IS NULL DESC,event_seq DESC,created_at DESC LIMIT ?) ORDER BY event_seq IS NULL,event_seq,created_at",
                (account_key, _cid(conversation), max(0, limit)),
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
                "DELETE FROM meta WHERE value=?",
                "DELETE FROM feed_items WHERE account_key=?",
            )
            for statement in statements if account_key is None else scoped:
                db.execute(statement) if account_key is None else db.execute(
                    statement, (account_key,)
                )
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


def _read_cursor(db, account_key, cid) -> Cursor:
    row = db.execute(
        "SELECT last_event_seq,last_message_id FROM chat_cursors WHERE account_key=? AND conversation_id=?",
        (account_key, cid),
    ).fetchone()
    return Cursor() if row is None else Cursor(int(row[0]), row[1])
