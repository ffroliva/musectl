from datetime import UTC, datetime
from pathlib import Path

import pytest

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


def test_since_aware_value_is_compared_in_utc(tmp_path: Path):
    from datetime import datetime

    store = FeedStore(tmp_path / "cache.db", "store")
    item = FeedItem(
        "utc",
        "daily",
        "title",
        "text",
        datetime.fromisoformat("2026-12-01T03:00:00+00:00"),
        None,
        (),
    )
    store.save_feed("account", [item])
    since = datetime.fromisoformat("2026-12-01T00:00:00-05:00")
    assert store.feed("account", since, 20) == []


def test_auth_logout_purges_feed_rows(tmp_path: Path):
    from musectl.adapters.sqlite.conversations import CacheStore

    cache = CacheStore(tmp_path / "cache.db", "store")
    cache.save_feed("account", [_item()])
    cache.purge()
    assert cache.feed("account", None, 20) == []


def test_redacted_policy_drops_feed_title_text_and_media_name(tmp_path: Path):
    from musectl.adapters.sqlite.feed import FeedStore
    from musectl.domain.feed import FeedMedia

    store = FeedStore(tmp_path / "cache.db", "redacted")
    item = _item()
    item = FeedItem(
        item.id,
        item.kind,
        item.title,
        item.text,
        item.created_at,
        item.updated_at,
        (FeedMedia("image", "private-name.jpg"),),
    )
    store.save_feed("account", [item])
    [saved] = store.feed("account", None, 20)
    assert saved.title is None
    assert saved.text == ""
    assert saved.media == (FeedMedia("image", ""),)


def test_cache_store_feed_obeys_off_policy(tmp_path: Path):
    from musectl.adapters.sqlite.conversations import CacheStore
    from musectl.domain.problem import MuseProblem

    cache = CacheStore(tmp_path / "off.db", "off")
    assert cache.save_feed("account", [_item()]) == (0, 0)
    assert not cache.path.exists()
    with pytest.raises(MuseProblem, match="the local cache is off"):
        cache.feed("account", None, 20)


def test_cache_store_feed_rejects_invalid_policy(tmp_path: Path):
    from musectl.adapters.sqlite.conversations import CacheStore
    from musectl.domain.problem import MuseProblem

    cache = CacheStore(tmp_path / "invalid.db", "invalid")
    items = [_item()]
    with pytest.raises(MuseProblem, match="MUSECTL_HISTORY must be"):
        cache.save_feed("account", items)
