"""CLI tests for ``musectl chat send``."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from musectl.cli import build_parser, run
from musectl.domain.chat_send import ChatReply
from musectl.domain.conversation import ChatChoice, ConversationId
from tests.cli.test_telemetry_recording import _latest_counters


def test_chat_send_json_shape_and_defaults(deps, gateway, capsys) -> None:
    gateway.reply = ChatReply("Auto picks a voice for you.")
    assert run(["chat", "send", "What does Auto voice mean?", "--json"], deps) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    body = json.loads(captured.out)
    assert body["status"] == "ok"
    assert body["reply"] == "Auto picks a voice for you."
    assert body["chat"] == "main"
    assert body["media"] is False
    assert isinstance(body["elapsed_seconds"], float)
    assert body["elapsed_seconds"] >= 0.0
    assert len(gateway.messages) == 1
    assert gateway.messages[0].text == "What does Auto voice mean?"
    assert gateway.messages[0].chat is ChatChoice.MAIN


def test_chat_send_plain_output_is_terminal_safe_and_not_truncated(
    deps, gateway, capsys
) -> None:
    long_reply = "Line 1 \x1b[31mred\x1b[0m\x07\n\n" + ("word " * 140)
    gateway.reply = ChatReply(long_reply)
    assert run(["chat", "send", "Explain"], deps) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "\x1b" not in captured.out
    assert "\x07" not in captured.out
    assert "Line 1 red\n\n" in captured.out
    assert captured.out.count("word ") == 140


def test_chat_send_chat_targets_and_timeout(deps, gateway, capsys) -> None:
    gateway.reply = ChatReply("Done.", ConversationId("side-7"), False)
    assert (
        run(
            ["chat", "send", "Hi", "--chat", "new", "--timeout", "15", "--json"],
            deps,
        )
        == 0
    )
    body = json.loads(capsys.readouterr().out)
    assert body["chat"] == "side-7"
    assert gateway.messages[0].chat is ChatChoice.NEW
    assert gateway.messages[0].timeout_s == 15.0

    assert run(["chat", "send", "Hi", "--chat", "side-7"], deps) == 0
    assert capsys.readouterr().out == "Done.\nChat: side-7\n"

    gateway.reply = ChatReply("Done.", None, False)
    assert run(["chat", "send", "Hi", "--chat", "new", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["chat"] is None
    assert run(["chat", "send", "Hi", "--chat", "new"], deps) == 0
    assert "Chat: unknown; see `musectl chat list`" in capsys.readouterr().out


def test_chat_send_media_in_reply_json_and_plain(deps, gateway, capsys) -> None:
    gateway.reply = ChatReply("Here it is.", media=True)
    assert run(["chat", "send", "Make a tune", "--json"], deps) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out)["media"] is True

    assert run(["chat", "send", "Make a tune"], deps) == 0
    captured = capsys.readouterr()
    assert captured.out == "Here it is.\n"
    assert len(captured.err.strip().splitlines()) == 1
    assert "media" in captured.err.lower()


@pytest.mark.parametrize(
    "argv",
    [
        ["chat", "send", "   "],
        ["chat", "send", "[link](https://example.com)"],
        ["chat", "send", "fish &amp; chips"],
        ["chat", "send", "hi", "--chat", "a/b"],
        ["chat", "send", "hi", "--timeout", "0"],
        ["chat", "send", "hi", "--timeout", "-5"],
    ],
)
def test_chat_send_refuses_invalid_input_before_sending(
    deps, gateway, argv, capsys
) -> None:
    assert run([*argv, "--json"], deps) == 2
    assert gateway.messages == []
    assert json.loads(capsys.readouterr().out)["error"]["type"].endswith(
        "#invalid-input"
    )


def test_chat_send_is_not_recorded_in_generation_history(deps, gateway, capsys) -> None:
    gateway.reply = ChatReply("Answer.")
    assert run(["chat", "send", "Question"], deps) == 0
    capsys.readouterr()
    assert deps.history.runs(10, False) == []
    counters = _latest_counters(Path(os.environ["MUSECTL_HOME"]))
    assert counters["transport"] == {"browser": 1}


def test_no_spend_refuses_a_chat_message_before_sending(
    deps, gateway, capsys, monkeypatch
) -> None:
    monkeypatch.setenv("MUSECTL_NO_SPEND", "true")
    assert run(["chat", "send", "Hi", "--json"], deps) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#spend-limit")
    assert gateway.messages == []


def test_chat_send_help_carries_required_warnings() -> None:
    parser = build_parser()
    chat = next(
        a.choices["chat"]
        for a in parser._actions
        if hasattr(a, "choices") and isinstance(a.choices, dict) and "chat" in a.choices
    )
    send = next(
        a.choices["send"]
        for a in chat._actions
        if hasattr(a, "choices") and isinstance(a.choices, dict) and "send" in a.choices
    )
    help_text = send.format_help().lower()
    for phrase in (
        "voice",
        "memory",
        "scheduled tasks",
        "linked devices",
        "untrusted private data",
        "does not prove",
        "quota",
        "not measured",
    ):
        assert phrase in help_text, phrase
