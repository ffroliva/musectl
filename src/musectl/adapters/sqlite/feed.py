"""Persistent Feed cache operations."""

import json
from datetime import UTC, datetime
from pathlib import Path

from musectl.adapters.history_sqlite import history_policy
from musectl.adapters.sqlite.db import connect
from musectl.domain.feed import FeedItem, FeedMedia
from musectl.domain.problem import invalid_input


class FeedStore:
    def __init__(self, path: Path, policy: str | None = None):
        self.path = path
        self.policy = policy if policy is not None else history_policy()

    def save_feed(self, account: str, items: list[FeedItem]) -> tuple[int, int]:
        if self.policy == "off":
            raise invalid_input("the local cache is off (MUSECTL_HISTORY=off)")
        new = updated = 0
        now = datetime.now(UTC).isoformat()
        with connect(self.path) as db:
            for item in items:
                row = db.execute(
                    "SELECT updated_at FROM feed_items WHERE account_key=? AND item_id=?",
                    (account, item.id),
                ).fetchone()
                if row is None:
                    new += 1
                elif row[0] != (
                    item.updated_at.isoformat() if item.updated_at else None
                ):
                    updated += 1
                db.execute(
                    "INSERT INTO feed_items VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(account_key,item_id) DO UPDATE SET kind=excluded.kind,title=excluded.title,text=excluded.text,created_at=excluded.created_at,updated_at=excluded.updated_at,media_json=excluded.media_json",
                    (
                        account,
                        item.id,
                        item.kind,
                        item.title,
                        item.text if self.policy == "store" else "",
                        item.created_at.isoformat(),
                        item.updated_at.isoformat() if item.updated_at else None,
                        json.dumps(
                            [{"kind": m.kind, "name": m.name} for m in item.media]
                        ),
                        now,
                    ),
                )
            newest = max(items, key=lambda i: (i.created_at, i.id), default=None)
            db.execute(
                "INSERT INTO feed_cursors VALUES(?,?,?,?) ON CONFLICT(account_key) DO UPDATE SET newest_created_at=excluded.newest_created_at,newest_item_id=excluded.newest_item_id,updated_at=excluded.updated_at",
                (
                    account,
                    newest.created_at.isoformat() if newest else None,
                    newest.id if newest else None,
                    now,
                ),
            )
        return new, updated

    def feed(self, account: str, since: datetime | None, limit: int) -> list[FeedItem]:
        if self.policy == "off":
            raise invalid_input("the local cache is off (MUSECTL_HISTORY=off)")
        if not self.path.exists():
            return []
        query = "SELECT item_id,kind,title,text,created_at,updated_at,media_json FROM feed_items WHERE account_key=?"
        params: list[object] = [account]
        if since:
            query += " AND created_at>=?"
            params.append(since.isoformat())
        query += " ORDER BY created_at DESC,item_id DESC LIMIT ?"
        params.append(limit)
        with connect(self.path) as db:
            return [
                FeedItem(
                    row[0],
                    row[1],
                    row[2],
                    row[3],
                    datetime.fromisoformat(row[4]),
                    datetime.fromisoformat(row[5]) if row[5] else None,
                    tuple(FeedMedia(**m) for m in json.loads(row[6])),
                )
                for row in db.execute(query, params)
            ]
