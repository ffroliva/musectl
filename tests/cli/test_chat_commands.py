import json
import os
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

import pytest

from musectl.adapters.sqlite import CacheStore
from musectl.cli import Deps, run
from musectl.domain.conversation import ConversationId, MediaLink
from tests.cli.test_telemetry_recording import _latest_counters
from tests.fake_conversations import ACCOUNT, FakeConversations, message, row
from tests.memory_history import MemoryHistory


@pytest.fixture
def port():
    return FakeConversations(
        [row(None, "Main", primary=True, unread=2), row("s-2", "Two", pinned=True)],
        (
            message("m1", 4, "hi", media=(MediaLink("image", "https://x.test/a.png"),)),
            message("m2", 9, "there"),
        ),
    )


@pytest.fixture
def chat_deps(tmp_path, gateway, port):
    store = CacheStore(tmp_path / "cache.db", "store")
    return Deps(
        gateway,
        nullcontext,
        MemoryHistory(),
        conversations=port,
        session=port,
        cache=lambda: store,
    )


def out(capsys):
    return json.loads(capsys.readouterr().out)


def test_list_json_shape(chat_deps, capsys):
    assert run(["chat", "list", "--json"], chat_deps) == 0
    body = out(capsys)
    assert body == {
        "conversations": [
            {
                "id": None,
                "title": "Main",
                "updated_at": "2026-12-01T09:30:00+00:00",
                "primary": True,
                "pinned": False,
                "unread": 2,
            },
            {
                "id": "s-2",
                "title": "Two",
                "updated_at": "2026-12-01T09:30:00+00:00",
                "primary": False,
                "pinned": True,
                "unread": 0,
            },
        ]
    }


def test_list_text_is_one_line_per_conversation(chat_deps, capsys):
    assert run(["chat", "list"], chat_deps) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("main ")
    assert "Main" in lines[0]
    assert lines[1].startswith("s-2 ")


def test_list_text_strips_terminal_controls_from_titles(chat_deps, port, capsys):
    port.rows = [row("s-1", "\x1b[31mred\x1b[0m\x07")]
    assert run(["chat", "list"], chat_deps) == 0
    assert "\x1b" not in capsys.readouterr().out


def test_empty_list_says_so(chat_deps, port, capsys):
    port.rows = []
    assert run(["chat", "list"], chat_deps) == 0
    assert capsys.readouterr().out.strip() == "No conversations."


def test_list_limit_is_checked_before_any_call(chat_deps, port, capsys):
    assert run(["chat", "list", "--limit", "0", "--json"], chat_deps) == 2
    assert port.calls == []
    assert out(capsys)["error"]["type"].endswith("#invalid-input")


def test_show_json_shape(chat_deps, capsys):
    assert run(["chat", "show", "s-1", "--json"], chat_deps) == 0
    assert out(capsys) == {
        "conversation": "s-1",
        "messages": [
            {
                "id": "m1",
                "role": "user",
                "text": "hi",
                "created_at": "2026-12-01T09:30:00+00:00",
                "complete": True,
                "media": [],
            },
            {
                "id": "m2",
                "role": "user",
                "text": "there",
                "created_at": "2026-12-01T09:30:00+00:00",
                "complete": True,
                "media": [],
            },
        ],
        "cursor": {"chat_event_seq": 9, "last_message_id": "m2"},
    }


def test_show_without_an_id_reads_the_main_chat(chat_deps, port, capsys):
    assert run(["chat", "show", "--json"], chat_deps) == 0
    assert out(capsys)["conversation"] is None
    assert ("transcript", None, 20) in port.calls


# `chat list` prints `main` for the main chat, so `main` must name it, not an id.
@pytest.mark.parametrize("command", ["show", "sync"])
def test_main_names_the_main_chat(chat_deps, port, capsys, command):
    assert run(["chat", command, "main", "--json"], chat_deps) == 0
    assert out(capsys)["conversation"] is None
    assert all(call[1] is None for call in port.calls if call[0] == "transcript")


def test_cached_show_of_main_reads_the_main_chat(chat_deps, capsys):
    assert run(["chat", "sync"], chat_deps) == 0
    capsys.readouterr()
    assert run(["chat", "show", "main", "--cached", "--json"], chat_deps) == 0
    assert [m["id"] for m in out(capsys)["messages"]] == ["m1", "m2"]


def test_show_json_omits_legacy_non_workspace_media_sources(chat_deps, port, capsys):
    from dataclasses import replace

    from musectl.domain.conversation import MediaLink

    port.messages = (
        message(
            "m1",
            1,
            media=(
                MediaLink("image", "https://cdn.example/a.png"),
                MediaLink("image", "workspace/a.png"),
            ),
        ),
    )
    assert run(["chat", "show", "--json"], replace(chat_deps, conversations=port)) == 0
    assert [item["source"] for item in out(capsys)["messages"][0]["media"]] == [
        "workspace/a.png"
    ]


def test_show_text_is_one_line_per_message(chat_deps, capsys):
    assert run(["chat", "show", "s-1"], chat_deps) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("m1 user ")
    assert "hi" in lines[0]
    assert "[image]" not in lines[0]
    assert len(lines) == 2


def test_show_text_keeps_a_message_on_one_line_and_clean(chat_deps, port, capsys):
    port.messages = (message("m1", 1, "a\nb\x1b[2Jc"),)
    assert run(["chat", "show", "s-1"], chat_deps) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert "\x1b" not in lines[0]


def test_show_text_strips_terminal_controls_from_message_ids(chat_deps, port, capsys):
    port.messages = (message("m\x1b]0;x\x07", 1, "hi"),)
    assert run(["chat", "show", "s-1"], chat_deps) == 0
    assert "\x1b" not in capsys.readouterr().out


def test_empty_transcript_says_so(chat_deps, port, capsys):
    port.messages = ()
    assert run(["chat", "show"], chat_deps) == 0
    assert capsys.readouterr().out.strip() == "No messages."


def test_an_invalid_id_fails_before_any_connection(chat_deps, port, capsys):
    for command in ("show", "sync"):
        assert run(["chat", command, "bad id!", "--json"], chat_deps) == 2
    assert port.calls == []
    capsys.readouterr()


def test_show_limit_is_checked_before_any_call(chat_deps, port):
    assert run(["chat", "show", "--limit", "501"], chat_deps) == 2
    assert port.calls == []


def test_sync_json_shape_and_cache(chat_deps, tmp_path, capsys):
    assert run(["chat", "sync", "s-1", "--json"], chat_deps) == 0
    assert out(capsys) == {
        "conversation": "s-1",
        "messages_saved": 2,
        "removed": 0,
        "cursor": {"chat_event_seq": 9, "last_message_id": "m2"},
    }
    store = CacheStore(tmp_path / "cache.db", "store")
    assert len(store.transcript(ACCOUNT, ConversationId("s-1"), 10).messages) == 2


def test_sync_text_and_from_beginning(chat_deps, port, capsys):
    assert run(["chat", "sync"], chat_deps) == 0
    assert "2 messages saved" in capsys.readouterr().out
    port.messages = port.messages[1:]
    assert run(["chat", "sync", "--from-beginning", "--json"], chat_deps) == 0
    assert out(capsys)["removed"] == 1


def test_cached_commands_never_touch_the_port(chat_deps, port, capsys):
    run(["chat", "list"], chat_deps)
    run(["chat", "sync", "s-1"], chat_deps)
    capsys.readouterr()
    seen = list(port.calls)

    assert run(["chat", "list", "--cached", "--json"], chat_deps) == 0
    assert {c["id"] for c in out(capsys)["conversations"]} == {None, "s-2", "s-1"}
    assert run(["chat", "show", "s-1", "--cached", "--json"], chat_deps) == 0
    body = out(capsys)
    assert [m["id"] for m in body["messages"]] == ["m1", "m2"]
    assert body["cursor"] == {"chat_event_seq": 9, "last_message_id": "m2"}
    assert port.calls == seen


def test_cached_with_nothing_stored_is_a_usage_error(chat_deps, capsys):
    assert run(["chat", "list", "--cached"], chat_deps) == 2
    assert "nothing cached yet; run musectl chat sync" in capsys.readouterr().err


def test_cached_works_without_a_noise_port(tmp_path, gateway, port, capsys):
    store = CacheStore(tmp_path / "cache.db", "store")
    with_port = Deps(
        gateway, nullcontext, MemoryHistory(), conversations=port, cache=lambda: store
    )
    run(["chat", "list"], with_port)
    capsys.readouterr()
    assert (
        run(["chat", "list", "--cached"], replace(with_port, conversations=None)) == 0
    )


@pytest.mark.parametrize("flag", ["noise", "browser"])
def test_cached_with_an_explicit_transport_is_refused(chat_deps, port, flag):
    assert run(["--transport", flag, "chat", "list", "--cached"], chat_deps) == 2
    assert port.calls == []


def test_cached_with_a_stored_transport_is_allowed(chat_deps, monkeypatch, capsys):
    run(["chat", "sync", "s-1"], chat_deps)
    capsys.readouterr()
    monkeypatch.setenv("MUSECTL_TRANSPORT", "noise")
    assert run(["chat", "list", "--cached"], chat_deps) == 0


def test_cached_with_the_cache_missing_is_refused(chat_deps):
    assert run(["chat", "list", "--cached"], replace(chat_deps, cache=None)) == 2


def test_sync_needs_a_cache(chat_deps, port):
    assert run(["chat", "sync"], replace(chat_deps, cache=None)) == 2
    assert port.calls == []


@pytest.mark.parametrize("argv", [["list"], ["show"], ["sync"]], ids=lambda a: a[0])
def test_no_noise_port_means_exit_two(gateway, capsys, argv):
    deps = Deps(gateway, nullcontext, MemoryHistory())
    assert run(["chat", *argv], deps) == 2
    assert "chat commands need the Noise transport" in capsys.readouterr().err


def test_the_browser_transport_cannot_read_chats(chat_deps, port):
    assert run(["--transport", "browser", "chat", "list"], chat_deps) == 2
    assert port.calls == []


def test_commands_report_their_transport(chat_deps, capsys):
    run(["chat", "list"], chat_deps)
    run(["chat", "list", "--cached"], chat_deps)
    capsys.readouterr()
    counters = _latest_counters(Path(os.environ["MUSECTL_HOME"]))
    assert counters["transport"] == {"noise": 1, "cache": 1}


def test_sync_all_json_shape(chat_deps, port, capsys):
    assert run(["chat", "sync", "--all", "--max-chats", "1", "--json"], chat_deps) == 0
    assert out(capsys) == {
        "synced": 1,
        "unchanged": 0,
        "failed": 0,
        "remaining": 1,
        "messages_saved": 2,
        "stopped": False,
    }


def test_sync_all_reports_what_is_left_after_a_rate_limit(chat_deps, port, capsys):
    from musectl.domain.problem import rate_limited

    real = port.transcript

    async def refuse_the_second(conversation, limit):
        if sum(c[0] == "transcript" for c in port.calls) == 1:
            raise rate_limited("request budget of 500 used up")
        return await real(conversation, limit)

    port.transcript = refuse_the_second
    assert run(["chat", "sync", "--all"], chat_deps) == 0
    text = capsys.readouterr().out
    assert "1 chats synced, 0 unchanged, 0 failed, 1 left" in text
    assert text.rstrip().endswith(
        "Stopped early to stay within the request limit; "
        "run the command again to continue."
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["s-1", "--all"],
        ["--max-chats", "5"],
        ["--all", "--from-beginning"],
        ["--all", "--max-chats", "0"],
        ["--all", "--max-chats", "401"],
    ],
    ids=["id", "max-without-all", "from-beginning", "zero", "too-many"],
)
def test_sync_all_with_id_is_usage_error(chat_deps, port, argv):
    assert run(["chat", "sync", *argv, "--json"], chat_deps) == 2
    assert port.calls == []


def test_sync_all_stopped_by_a_lost_connection_prints_counts_and_fails(
    chat_deps, port, capsys
):
    from musectl.domain.problem import network

    real = port.transcript

    async def lose_the_second(conversation, limit):
        if sum(c[0] == "transcript" for c in port.calls) == 1:
            raise network("closed while communicating with Muse")
        return await real(conversation, limit)

    port.transcript = lose_the_second
    assert run(["chat", "sync", "--all", "--json"], chat_deps) == 42
    body = out(capsys)
    assert (body["synced"], body["remaining"], body["stopped"]) == (1, 1, True)
    assert body["error"]["type"].endswith("#network")


def test_sync_all_stopped_before_the_list_says_so(chat_deps, port, capsys):
    from musectl.domain.problem import rate_limited

    port.list_error = rate_limited("HTTP status 429 from Muse at /api/session/list")
    assert run(["chat", "sync", "--all"], chat_deps) == 0
    assert capsys.readouterr().out.strip() == (
        "Stopped before the chat list was read; run the command again."
    )
    assert run(["chat", "sync", "--all", "--json"], chat_deps) == 0
    body = out(capsys)
    assert (body["remaining"], body["stopped"]) == (None, True)
