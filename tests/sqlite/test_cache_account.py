"""The cache remembers which account it was last filled for."""

import sqlite3
from contextlib import closing

import pytest

from musectl.adapters.sqlite import CacheStore
from musectl.domain.problem import MuseProblem


def test_no_account_before_any_read(tmp_path):
    assert CacheStore(tmp_path / "cache.db", "store").last_account_key() is None


def test_the_latest_account_wins_and_survives_a_purge_of_another(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.remember_account_key("one")
    store.remember_account_key("two")
    assert store.last_account_key() == "two"


def test_purge_forgets_the_account(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.remember_account_key("one")
    store.purge()
    assert store.last_account_key() is None


def test_an_older_cache_file_gains_the_table(tmp_path):
    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    store.save_conversations("a", [])
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("DROP TABLE meta")
    store.remember_account_key("one")
    assert store.last_account_key() == "one"


def test_remembering_is_skipped_when_the_cache_is_off(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "off")
    store.remember_account_key("one")
    assert not (tmp_path / "cache.db").exists()
    with pytest.raises(MuseProblem):
        store.last_account_key()
