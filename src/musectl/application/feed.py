"""Feed synchronization and offline reads."""

from dataclasses import dataclass
from datetime import datetime

from musectl.application.ports import FeedCachePort, FeedPort
from musectl.domain.feed import FeedItem


@dataclass(frozen=True)
class FeedSyncOutcome:
    new: int
    updated: int
    total: int


async def sync_feed(
    port: FeedPort, store: FeedCachePort, timezone: str
) -> FeedSyncOutcome:
    store.last_account_key()  # validates cache policy before any request is sent
    items = await port.read_feed(timezone)
    account = await port.account_key()
    new, updated = store.save_feed(account, items)
    store.remember_account_key(account)
    return FeedSyncOutcome(new, updated, len(items))


def show_feed(
    store: FeedCachePort, since: datetime | None, limit: int
) -> list[FeedItem]:
    account = store.last_account_key()
    if account is None:
        return []
    return store.feed(account, since, limit)
