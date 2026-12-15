import sqlite3
from datetime import UTC, datetime

import pytest

from musectl.adapters.sqlite import CacheStore, account_key
from musectl.adapters.sqlite import db as cache_db
from musectl.domain.conversation import (
    ConversationId,
    ConversationSummary,
    MediaLink,
    Message,
    MessageRole,
    Transcript,
)
from musectl.domain.search import SearchHit, SearchQuery

STAMP = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
ONE, TWO = account_key("one"), account_key("two")
CHAT = ConversationId.parse("s-1")


def msg(ident, text, seq=1, media=()):
    return Message(ident, MessageRole.USER, text, media, STAMP, True, seq)


def find(store, account, text, limit=20, conversation=None):
    return store.search(account, SearchQuery.parse(text), limit, conversation)


@pytest.fixture
def store(tmp_path):
    return CacheStore(tmp_path / "cache.db", "store")


def test_hit_carries_chat_role_date_snippet_and_media(store):
    store.save_conversations(ONE, (ConversationSummary(CHAT, "Foxes", STAMP),))
    media = (MediaLink("image", "https://x.test/a.png?sig=1"),)
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "a red fox", 1, media),)))
    assert find(store, ONE, "FOX") == [
        SearchHit(
            "s-1",
            "Foxes",
            "m1",
            MessageRole.USER,
            STAMP,
            "a red [fox]",
            ("image",),
            False,
        )
    ]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ('"', 0),
        ("*", 0),
        ("- * \"'", 0),
        ("-x", 1),
        ("AND", 1),
        ("NEAR(", 1),
        ("col:x", 1),
        ('"quoted', 1),
        ("cafe", 1),
        ("a OR b", 0),
    ],
)
def test_search_treats_fts_syntax_as_literal_text(store, text, found):
    store.apply_transcript(
        ONE,
        Transcript(None, (msg("m1", 'Café NEAR the river, col:x AND -x "quoted"'),)),
    )
    assert len(find(store, ONE, text)) == found


def test_main_chat_and_conversation_filter(store):
    store.apply_transcript(ONE, Transcript(None, (msg("m1", "fox in main"),)))
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m2", "fox in chat"),)))
    assert {h.message_id for h in find(store, ONE, "fox")} == {"m1", "m2"}
    main = find(store, ONE, "fox", conversation="main")
    assert [(h.conversation_id, h.message_id) for h in main] == [(None, "m1")]
    assert [h.message_id for h in find(store, ONE, "fox", conversation=CHAT)] == ["m2"]
    assert len(find(store, ONE, "fox", limit=1)) == 1


def test_search_is_scoped_to_the_account(store):
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "secret fox"),)))
    store.apply_transcript(TWO, Transcript(CHAT, (msg("m1", "other fox"),)))
    assert [h.snippet for h in find(store, ONE, "fox")] == ["secret [fox]"]
    assert [h.snippet for h in find(store, TWO, "fox")] == ["other [fox]"]
    assert find(store, account_key("three"), "fox") == []


def test_search_survives_per_account_purge(store):
    for i in range(30):
        store.apply_transcript(ONE, Transcript(CHAT, (msg(f"a{i}", f"fox {i}", i),)))
    store.apply_transcript(TWO, Transcript(CHAT, (msg("b1", "fox of two"),)))
    store.purge(ONE)  # also vacuums
    assert find(store, ONE, "fox") == []
    assert [h.message_id for h in find(store, TWO, "fox")] == ["b1"]
    store.apply_transcript(ONE, Transcript(CHAT, (msg("a1", "new fox"),)))
    assert [h.message_id for h in find(store, ONE, "fox")] == ["a1"]
    store.purge()
    assert find(store, TWO, "fox") == []


def test_search_follows_new_and_removed_messages(store):
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "old fox", 1),)))
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "edited wolf", 1),)))
    assert find(store, ONE, "fox") == []
    assert [h.removed for h in find(store, ONE, "wolf")] == [False]
    store.apply_transcript(
        ONE, Transcript(CHAT, (msg("m2", "a new wolf", 2),)), full=True
    )
    hits = {h.message_id: h.removed for h in find(store, ONE, "wolf")}
    assert hits == {"m1": True, "m2": False}


def test_fresh_cache_reaches_v2(store):
    find(store, ONE, "fox")
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2


def test_v1_cache_migrates_and_is_searchable(tmp_path):
    path = tmp_path / "cache.db"
    with sqlite3.connect(path) as db:
        for statement in cache_db.SCHEMA[0].split(";\n"):
            db.execute(statement)
        db.execute(
            "INSERT INTO messages(account_key,conversation_id,message_id,role,content,media_json,complete) VALUES(?,?,?,?,?,?,1)",
            (ONE, "s-1", "m1", "assistant", "an old fox", "[]"),
        )
        db.execute("PRAGMA user_version=1")
    store = CacheStore(path, "store")
    assert [h.message_id for h in find(store, ONE, "fox")] == ["m1"]
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2


def test_redacted_text_is_not_searchable(tmp_path):
    store = CacheStore(tmp_path / "cache.db", "redacted")
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "a fox"),)))
    assert find(store, ONE, "fox") == []


def test_search_is_refused_when_the_cache_is_off(tmp_path):
    from musectl.domain.problem import MuseProblem

    with pytest.raises(MuseProblem, match="cache is off"):
        find(CacheStore(tmp_path / "cache.db", "off"), ONE, "fox")
