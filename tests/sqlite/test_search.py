import sqlite3
from contextlib import closing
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
from musectl.domain.problem import MuseProblem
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
        ("fox !", 1),
    ],
)
def test_search_treats_fts_syntax_as_literal_text(store, text, found):
    store.apply_transcript(
        ONE,
        Transcript(
            None, (msg("m1", 'Café NEAR the river fox, col:x AND -x "quoted"'),)
        ),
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
    store.apply_transcript(TWO, Transcript(CHAT, (msg("b1", "wolf of two"),)))
    assert find(store, TWO, "fox") == []
    assert [h.message_id for h in find(store, TWO, "wolf")] == ["b1"]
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
    store = CacheStore(tmp_path / "cache.db", "off")
    with pytest.raises(MuseProblem, match="cache is off"):
        find(store, ONE, "fox")


def _bytes(path):
    return b"".join(
        p.read_bytes() for p in (path, path.with_name(path.name + "-wal")) if p.exists()
    )


def test_purge_leaves_no_indexed_word_in_the_file(store):
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "zanzibarword"),)))
    store.apply_transcript(TWO, Transcript(CHAT, (msg("m1", "keepme"),)))
    store.purge(ONE)
    assert b"zanzibarword" not in _bytes(store.path)
    assert [h.message_id for h in find(store, TWO, "keepme")] == ["m1"]


def test_redacting_drops_the_words_from_the_index(tmp_path):
    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "zanzibarword"),))
    )
    redacted = CacheStore(path, "redacted")
    redacted.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "zanzibarword"),)))
    redacted.compact_search_index()
    assert b"zanzibarword" not in _bytes(path)


def test_any_index_create_failure_keeps_the_cache_usable(store, monkeypatch):
    monkeypatch.setattr(
        cache_db,
        "SEARCH_INDEX",
        ("CREATE VIRTUAL TABLE messages_fts USING fts5(content, tokenize='nosuch')",),
    )
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "a fox"),)))
    assert [m.id for m in store.transcript(ONE, CHAT, 5).messages] == ["m1"]
    with pytest.raises(MuseProblem, match="has no FTS5"):
        find(store, ONE, "fox")


def test_v2_cache_without_fts5_still_writes_then_recovers(store, monkeypatch):
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "old fox", 1),)))
    with monkeypatch.context() as patch:
        patch.setattr(cache_db, "_search_index_usable", lambda db: False)
        patch.setattr(
            cache_db,
            "SEARCH_INDEX",
            ("CREATE VIRTUAL TABLE messages_fts USING no_fts5_here(content)",),
        )
        store.apply_transcript(
            ONE, Transcript(CHAT, (msg("m1", "old wolf", 1), msg("m2", "new fox", 2)))
        )
        assert len(store.transcript(ONE, CHAT, 5).messages) == 2
        with pytest.raises(MuseProblem, match="has no FTS5"):
            find(store, ONE, "fox")
    assert [h.message_id for h in find(store, ONE, "fox")] == ["m2"]
    assert [h.message_id for h in find(store, ONE, "wolf")] == ["m1"]


def test_match_failure_is_a_search_input_problem(store, monkeypatch):
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "a fox"),)))
    monkeypatch.setattr(SearchQuery, "fts", lambda self: "AND AND")
    with pytest.raises(MuseProblem, match="search text could not be used"):
        find(store, ONE, "fox")


def test_cached_chats_counts_chats_with_messages(store):
    store.save_conversations(ONE, (ConversationSummary(CHAT, "Listed", STAMP),))
    assert store.cached_chats(ONE) == 0
    store.apply_transcript(ONE, Transcript(None, (msg("m1", "a fox"),)))
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m2", "a fox"),)))
    store.apply_transcript(TWO, Transcript(CHAT, (msg("m3", "a fox"),)))
    assert store.cached_chats(ONE) == 2


_SHADOWS = ("data", "idx", "content", "docsize", "config")


def _cache_with_orphan_shadow_tables(path, version):
    """The index's plain shadow tables, as a SQLite without FTS5 sees them."""
    with sqlite3.connect(path) as db:
        for statement in cache_db.SCHEMA[0].split(";\n"):
            db.execute(statement)
        for name in _SHADOWS:
            db.execute(f"CREATE TABLE messages_fts_{name}(id, block)")
            word = "version" if name == "config" else "zanzibarword"
            db.execute(f"INSERT INTO messages_fts_{name} VALUES(1, ?)", (word,))
        db.execute(f"PRAGMA user_version={version}")


def test_purge_without_fts5_leaves_no_indexed_word(tmp_path):
    version = 2
    path = tmp_path / "cache.db"
    _cache_with_orphan_shadow_tables(path, version)
    store = CacheStore(path, "store")
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "a fox"),)))
    store.purge(ONE)
    assert b"zanzibarword" not in _bytes(path)


class _BusyWal:
    def __init__(self):
        self.checkpoints = 0

    def execute(self, sql, *args):
        self.checkpoints += "wal_checkpoint" in sql
        return self

    def fetchone(self):
        return (1, 0, 0)  # busy: a reader holds the log

    def close(self):
        pass


def test_a_busy_checkpoint_is_reported(tmp_path, monkeypatch):
    fake = _BusyWal()
    monkeypatch.setattr(cache_db.sqlite3, "connect", lambda *a, **k: fake)
    with pytest.raises(MuseProblem, match="run the command again"):
        cache_db.checkpoint_vacuum(tmp_path / "cache.db")
    assert fake.checkpoints == 1


def _opcodes_to_edit_one_message(tmp_path, count):
    store = CacheStore(tmp_path / f"cache{count}.db", "store")
    store.apply_transcript(
        ONE, Transcript(CHAT, tuple(msg(f"m{i}", f"fox {i}", i) for i in range(count)))
    )
    db = sqlite3.connect(store.path)
    steps = [0]

    def tick():
        steps[0] += 1
        return 0

    db.set_progress_handler(tick, 1)
    db.execute(
        "UPDATE messages SET content='wolf' WHERE account_key=? AND conversation_id='s-1' AND message_id='m7'",
        (ONE,),
    )
    db.rollback()
    db.close()
    return steps[0]


def test_editing_a_message_does_not_scan_the_index(tmp_path):
    small = _opcodes_to_edit_one_message(tmp_path, 50)
    large = _opcodes_to_edit_one_message(tmp_path, 2000)
    assert large < 2 * small


def test_redacted_sync_optimizes_only_when_it_clears_text(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m0", "older text", 0), msg("m1", "a fox", 1)))
    )
    statements = _trace_statements(monkeypatch)
    redacted = CacheStore(path, "redacted")
    redacted.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "a fox", 1),)))
    redacted.compact_search_index()
    assert statements.count(cache_db.OPTIMIZE_SEARCH_INDEX) == 1
    redacted.apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "a fox", 1), msg("m2", "new", 2)))
    )
    redacted.compact_search_index()
    assert statements.count(cache_db.OPTIMIZE_SEARCH_INDEX) == 1


def test_cache_statements_need_no_json1(tmp_path, monkeypatch):
    real_connect = sqlite3.connect
    statements = []

    def traced(*args, **kwargs):
        db = real_connect(*args, **kwargs)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(cache_db.sqlite3, "connect", traced)
    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "a fox", 1),))
    )
    CacheStore(path, "redacted").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "a fox", 1),))
    )
    assert statements
    assert not [s for s in statements if "json_" in s.lower()]


def test_redacted_sync_clears_text_of_messages_removed_upstream(tmp_path):
    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE,
        Transcript(CHAT, (msg("m1", "removedword", 1), msg("m2", "keptword", 2))),
    )
    redacted = CacheStore(path, "redacted")
    redacted.apply_transcript(
        ONE, Transcript(CHAT, (msg("m2", "keptword", 2),)), full=True
    )
    redacted.compact_search_index()
    assert find(redacted, ONE, "removedword") == []
    with closing(sqlite3.connect(path)) as db:
        row = db.execute(
            "SELECT content, removed_upstream_at FROM messages WHERE account_key=? AND conversation_id=? AND message_id=?",
            (ONE, "s-1", "m1"),
        ).fetchone()
    assert row[0] is None
    assert row[1] is not None
    assert b"removedword" not in _bytes(path)


def test_redacted_removal_optimizes_only_when_it_clears_text(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "zanzibarword", 1),))
    )
    statements = _trace_statements(monkeypatch)
    redacted = CacheStore(path, "redacted")
    redacted.apply_transcript(
        ONE, Transcript(CHAT, (msg("m2", "fresh", 2),)), full=True
    )
    redacted.compact_search_index()
    assert statements.count(cache_db.OPTIMIZE_SEARCH_INDEX) == 1
    assert b"zanzibarword" not in _bytes(path)
    redacted.apply_transcript(
        ONE, Transcript(CHAT, (msg("m2", "fresh", 2),)), full=True
    )
    redacted.compact_search_index()
    assert statements.count(cache_db.OPTIMIZE_SEARCH_INDEX) == 1


def test_redacted_partial_sync_clears_text_outside_the_window(tmp_path):
    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "secret", 1), msg("m2", "later", 2)))
    )
    redacted = CacheStore(path, "redacted")
    redacted.apply_transcript(ONE, Transcript(CHAT, (msg("m2", "later", 2),)))
    redacted.compact_search_index()
    assert find(redacted, ONE, "secret") == []
    with closing(sqlite3.connect(path)) as db:
        row = db.execute(
            "SELECT content FROM messages WHERE account_key=? AND conversation_id=? AND message_id=?",
            (ONE, "s-1", "m1"),
        ).fetchone()
    assert row == (None,)
    assert b"secret" not in _bytes(path)


def _trace_statements(monkeypatch):
    real_connect = sqlite3.connect
    statements: list[str] = []

    def traced(*args, **kwargs):
        db = real_connect(*args, **kwargs)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(cache_db.sqlite3, "connect", traced)
    return statements


def test_pending_compaction_survives_interruption_across_stores(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "zanzibarword", 1),))
    )
    CacheStore(path, "redacted").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "zanzibarword", 1),))
    )
    # Simulate an interrupted process: a new CacheStore opens the same file later.
    statements = _trace_statements(monkeypatch)
    fresh = CacheStore(path, "redacted")
    fresh.compact_search_index()
    optimizes = [s for s in statements if s == cache_db.OPTIMIZE_SEARCH_INDEX]
    assert len(optimizes) == 1
    assert b"zanzibarword" not in _bytes(path)
    with closing(sqlite3.connect(path)) as db:
        marker = db.execute(
            "SELECT value FROM meta WHERE key='search_compaction_pending'"
        ).fetchone()
    assert marker is None
    statements.clear()
    CacheStore(path, "redacted").compact_search_index()
    assert not [s for s in statements if s == cache_db.OPTIMIZE_SEARCH_INDEX]


def test_compact_without_marker_or_clear_does_not_optimize(tmp_path, monkeypatch):
    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "a fox", 1),))
    )
    statements = _trace_statements(monkeypatch)
    CacheStore(path, "redacted").compact_search_index()
    assert not [s for s in statements if s == cache_db.OPTIMIZE_SEARCH_INDEX]
    missing = tmp_path / "missing.db"
    CacheStore(missing, "redacted").compact_search_index()
    assert not missing.exists()


def test_pending_compaction_survives_busy_optimize_connection(tmp_path, monkeypatch):
    from musectl.adapters.sqlite import conversations
    from musectl.domain.problem import busy

    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "zanzibarword", 1),))
    )
    redacted = CacheStore(path, "redacted")
    redacted.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "zanzibarword", 1),)))

    real_connect = conversations.connect
    failed = False

    def busy_once(db_path):
        nonlocal failed
        if not failed:
            failed = True
            raise busy("another musectl process is using the local cache")
        return real_connect(db_path)

    monkeypatch.setattr(conversations, "connect", busy_once)
    with pytest.raises(MuseProblem, match="another musectl process"):
        redacted.compact_search_index()
    statements = _trace_statements(monkeypatch)
    CacheStore(path, "redacted").compact_search_index()
    optimizes = [s for s in statements if s == cache_db.OPTIMIZE_SEARCH_INDEX]
    assert len(optimizes) == 1
    assert b"zanzibarword" not in _bytes(path)


def test_redacted_rerun_checkpoints_again_after_busy_checkpoint(tmp_path, monkeypatch):
    from musectl.adapters.sqlite import conversations

    path = tmp_path / "cache.db"
    CacheStore(path, "store").apply_transcript(
        ONE, Transcript(CHAT, (msg("m1", "zanzibarword", 1),))
    )
    redacted = CacheStore(path, "redacted")
    redacted.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "zanzibarword", 1),)))

    with monkeypatch.context() as patch:
        patch.setattr(cache_db, "_truncate_wal", lambda _db: False)
        with pytest.raises(MuseProblem, match="run the command again"):
            redacted.compact_search_index()

    with closing(sqlite3.connect(path)) as db:
        marker = db.execute(
            "SELECT value FROM meta WHERE key='search_compaction_pending'"
        ).fetchone()
    assert marker is None

    real_checkpoint = conversations.checkpoint
    calls = []
    monkeypatch.setattr(
        conversations,
        "checkpoint",
        lambda db_path: (calls.append(db_path), real_checkpoint(db_path)),
    )
    statements = _trace_statements(monkeypatch)
    CacheStore(path, "redacted").compact_search_index()
    assert len(calls) == 1
    assert not [s for s in statements if s == cache_db.OPTIMIZE_SEARCH_INDEX]
    assert b"zanzibarword" not in _bytes(path)


def test_marker_set_during_checkpoint_is_not_lost(tmp_path, monkeypatch):
    from musectl.adapters.sqlite import conversations

    path = tmp_path / "cache.db"
    other = ConversationId.parse("s-2")
    store = CacheStore(path, "store")
    store.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "firstsecret", 1),)))
    store.apply_transcript(ONE, Transcript(other, (msg("m2", "secondsecret", 1),)))
    redacted = CacheStore(path, "redacted")
    redacted.apply_transcript(ONE, Transcript(CHAT, (msg("m1", "firstsecret", 1),)))

    real_checkpoint = conversations.checkpoint

    def checkpoint_while_another_writes(db_path):
        real_checkpoint(db_path)
        CacheStore(db_path, "redacted").apply_transcript(
            ONE, Transcript(other, (msg("m2", "secondsecret", 1),))
        )

    with monkeypatch.context() as patch:
        patch.setattr(conversations, "checkpoint", checkpoint_while_another_writes)
        redacted.compact_search_index()

    with closing(sqlite3.connect(path)) as db:
        marker = db.execute(
            "SELECT value FROM meta WHERE key='search_compaction_pending'"
        ).fetchone()
    assert marker == ("1",)

    statements = _trace_statements(monkeypatch)
    CacheStore(path, "redacted").compact_search_index()
    assert statements.count(cache_db.OPTIMIZE_SEARCH_INDEX) == 1
    assert b"secondsecret" not in _bytes(path)
