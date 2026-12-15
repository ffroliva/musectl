from datetime import UTC, datetime
from pathlib import Path

from musectl.adapters.sqlite.feed import FeedStore
from musectl.domain.feed import FeedItem


def _item(identity="a", updated=1):
    return FeedItem(
        identity,
        "daily",
        "title",
        "text",
        datetime.fromtimestamp(1, UTC),
        datetime.fromtimestamp(updated, UTC),
        (),
    )


def test_sync_is_idempotent_and_changed_item_is_updated_not_duplicated(tmp_path: Path):
    store = FeedStore(tmp_path / "cache.db", "store")
    assert store.save_feed("account", [_item()]) == (1, 0)
    assert store.save_feed("account", [_item()]) == (0, 0)
    assert store.save_feed("account", [_item(updated=2)]) == (0, 1)
    assert len(store.feed("account", None, 20)) == 1


def test_equal_timestamps_are_not_missed_and_accounts_are_scoped(tmp_path: Path):
    store = FeedStore(tmp_path / "cache.db", "store")
    store.save_feed("one", [_item("a"), _item("b")])
    assert len(store.feed("one", None, 20)) == 2
    assert store.feed("two", None, 20) == []


def test_auth_logout_purges_feed_rows(tmp_path: Path):
    from musectl.adapters.sqlite.conversations import CacheStore

    cache = CacheStore(tmp_path / "cache.db", "store")
    cache.save_feed("account", [_item()])
    cache.purge("account")
    assert cache.feed("account", None, 20) == []
