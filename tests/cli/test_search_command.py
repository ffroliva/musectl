import json
from contextlib import nullcontext

import pytest

from musectl.adapters.sqlite import CacheStore
from musectl.adapters.sqlite import db as cache_db
from musectl.cli import Deps, run
from musectl.domain.conversation import ConversationId, MediaLink, Transcript
from tests.fake_conversations import ACCOUNT, FakeConversations, message
from tests.memory_history import MemoryHistory


@pytest.fixture
def port():
    return FakeConversations()


@pytest.fixture
def store(tmp_path):
    return CacheStore(tmp_path / "cache.db", "store")


@pytest.fixture
def deps(gateway, port, store):
    return Deps(
        gateway,
        nullcontext,
        MemoryHistory(),
        conversations=port,
        session=port,
        cache=lambda: store,
    )


def _fill(store):
    media = (MediaLink("image", "https://x.test/a.png"),)
    store.apply_transcript(
        ACCOUNT, Transcript(None, (message("m1", 1, "a red fox", media=media),))
    )
    store.apply_transcript(
        ACCOUNT,
        Transcript(ConversationId("s-2"), (message("m2", 1, "fox \x1b[31mred"),)),
    )
    store.remember_account_key(ACCOUNT)


def test_search_json_schema(deps, store, port, capsys):
    _fill(store)
    assert run(["search", "red fox", "--chat", "main", "--json"], deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert body == {
        "hits": [
            {
                "conversation_id": None,
                "conversation_title": None,
                "message_id": "m1",
                "role": "user",
                "created_at": "2026-12-01T09:30:00+00:00",
                "snippet": "a [red] [fox]",
                "media_kinds": ["image"],
                "removed": False,
            }
        ],
        "cached_chats": 2,
    }
    assert port.calls == []


def test_search_text_is_one_safe_line_per_hit(deps, store, port, capsys):
    _fill(store)
    assert run(["search", "fox", "--limit", "5"], deps) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert "main m1 user 2026-12-01T09:30:00+00:00 a red [fox] [image]" in lines
    assert all("\x1b" not in line for line in lines)
    assert port.calls == []


def test_no_match_and_nothing_cached(deps, store, capsys):
    assert run(["search", "fox"], deps) == 0
    assert "nothing cached yet; run musectl chat sync" in capsys.readouterr().out
    _fill(store)
    assert run(["search", "wolf", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {"hits": [], "cached_chats": 2}
    assert run(["search", "wolf"], deps) == 0
    assert capsys.readouterr().out.strip() == "No matches."


@pytest.mark.parametrize(
    "argv",
    [
        ["search", "   "],
        ["search", "fox", "--limit", "0"],
        ["search", "fox", "--limit", "201"],
        ["search", "fox", "--chat", "no good"],
    ],
)
def test_bad_input_is_refused_offline(deps, store, port, argv):
    assert run(argv, deps) == 2
    assert port.calls == []
    assert not store.path.exists()


def test_without_fts5_other_commands_work(deps, store, monkeypatch, capsys):
    monkeypatch.setattr(
        cache_db,
        "SEARCH_INDEX",
        ("CREATE VIRTUAL TABLE messages_fts USING no_fts5_here(content)",),
    )
    _fill(store)
    assert run(["chat", "show", "--cached", "--json"], deps) == 0
    assert [m["id"] for m in json.loads(capsys.readouterr().out)["messages"]] == ["m1"]
    assert run(["search", "fox", "--json"], deps) != 0
    assert "has no FTS5" in capsys.readouterr().out


def test_listed_chats_without_messages_still_give_the_hint(deps, store, capsys):
    from musectl.domain.conversation import ConversationSummary

    store.save_conversations(ACCOUNT, (ConversationSummary(None, "Main", None),))
    store.remember_account_key(ACCOUNT)
    assert run(["search", "fox"], deps) == 0
    assert "nothing cached yet; run musectl chat sync --all" in capsys.readouterr().out


def test_control_characters_are_refused_offline(deps, store, port):
    assert run(["search", "fox\x00"], deps) == 2
    assert port.calls == []
    assert not store.path.exists()


@pytest.mark.parametrize("flag", ["noise", "browser"])
def test_search_with_explicit_transport_is_refused(deps, store, port, flag):
    expected = run(["chat", "list", "--cached", "--transport", flag], deps)
    actual = run(["--transport", flag, "search", "x"], deps)
    assert expected == 2
    assert actual == expected
    assert port.calls == []
    assert not store.path.exists()
