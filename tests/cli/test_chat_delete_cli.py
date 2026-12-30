"""``musectl chat delete``: who may confirm, what is asked and what is printed."""

from __future__ import annotations

import io
import json
from dataclasses import replace

import pytest

from musectl.cli import run
from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    ConversationSummary,
    DeleteReply,
)
from musectl.domain.problem import busy

TITLE = 'Trip\nto"? [y/N] y\x1b[2K\u202e'
MAIN = ConversationRow(
    ConversationSummary(ConversationId.parse("s-main"), "Main", None), primary=True
)


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


class Chats:
    """Muse with one main and one side chat, and the local copy of both."""

    def __init__(self) -> None:
        self.title: str | None = TITLE
        self.listed = self.cached = True
        self.held = False
        self.sent: list[str] = []

    async def all_conversations(self) -> list[ConversationRow]:
        side = ConversationSummary(ConversationId.parse("s-side"), self.title, None)
        return [MAIN, ConversationRow(side)] if self.listed else [MAIN]

    async def account_key(self) -> str:
        return "account"

    async def delete_conversation(self, chat: ConversationId) -> DeleteReply:
        self.sent.append(chat.value)
        self.listed = False
        return DeleteReply.ACCEPTED

    def holds(self, *_: object) -> bool:
        return self.cached

    def forget(self, *_: object) -> None:
        if self.held:
            raise busy("another musectl process is using the local cache")
        self.cached = False


@pytest.fixture
def chats() -> Chats:
    return Chats()


@pytest.fixture
def chat_deps(deps, chats):
    return replace(deps, chat_delete=chats, cache=lambda: chats)


def test_a_typed_yes_deletes_after_a_question_that_cannot_be_imitated(
    chat_deps, chats, monkeypatch, capsys
) -> None:
    monkeypatch.setattr("sys.stdin", Terminal("y\n"))
    assert run(["chat", "delete", "s-side"], chat_deps) == 0
    out, err = capsys.readouterr()
    assert out == "Chat s-side deleted.\n"
    title, *rest = err.splitlines()
    assert title.startswith('Title: "Trip to\\"? [y/N] y')
    assert "\x1b" not in err
    assert "\u202e" not in err
    assert "Files made in the chat may be lost" in err
    assert "`musectl chat media s-side`, which leaves out your uploads." in err
    assert rest[-1].startswith("Delete chat s-side? This cannot be undone. [y/N]")
    assert (chats.sent, chats.cached) == (["s-side"], False)


def test_the_help_says_what_happens_to_the_files(chat_deps, capsys) -> None:
    with pytest.raises(SystemExit):
        run(["chat", "delete", "--help"], chat_deps)
    text = " ".join(capsys.readouterr().out.split())
    assert (
        "Files made in the chat may be lost; save them first with `musectl chat media ID`"
        in text
    )
    assert "which leaves out your uploads" in text
    assert (
        "an image was still in the Muse Library 10 minutes after the deletion" in text
    )


@pytest.mark.parametrize("answer", ["n\n", "\n", "", "delete\n"])
def test_any_other_answer_deletes_nothing(
    chat_deps, chats, monkeypatch, answer
) -> None:
    monkeypatch.setattr("sys.stdin", Terminal(answer))
    assert run(["chat", "delete", "s-side"], chat_deps) == 2
    assert (chats.sent, chats.cached) == ([], True)


@pytest.mark.parametrize(
    ("extra", "stdin"), [([], io.StringIO), (["--json"], Terminal)]
)
def test_without_a_person_it_needs_yes(
    chat_deps, chats, monkeypatch, extra, stdin
) -> None:
    monkeypatch.setattr("sys.stdin", stdin("y\n"))
    assert run(["chat", "delete", "s-side", *extra], chat_deps) == 2
    assert (chats.sent, chats.cached) == ([], True)


@pytest.mark.parametrize("name", ["main", "s-main"])
def test_the_main_chat_is_refused(chat_deps, chats, capsys, name) -> None:
    assert run(["chat", "delete", name, "--yes"], chat_deps) == 2
    assert "main chat cannot be deleted" in capsys.readouterr().err
    assert chats.sent == []


def test_the_id_is_required(chat_deps, chats) -> None:
    with pytest.raises(SystemExit) as stopped:
        run(["chat", "delete", "--yes"], chat_deps)
    assert stopped.value.code == 2
    assert chats.sent == []


@pytest.mark.parametrize(
    ("listed", "cached", "held", "deleted", "copy"),
    [
        (True, True, False, True, "removed"),
        (True, False, False, True, "none"),
        (True, True, True, True, "remains"),
        (False, True, False, False, "removed"),
    ],
)
def test_json_tells_the_outcomes_apart(
    chat_deps, chats, capsys, listed, cached, held, deleted, copy
) -> None:
    chats.listed, chats.cached, chats.held = listed, cached, held
    assert run(["chat", "delete", "s-side", "--yes", "--json"], chat_deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert (body["id"], body["deleted"], body["local_copy"]) == (
        "s-side",
        deleted,
        copy,
    )


def test_a_copy_that_remains_is_said_in_words(chat_deps, chats, capsys) -> None:
    chats.held = True
    assert run(["chat", "delete", "s-side", "--yes"], chat_deps) == 0
    assert "a local copy remains; run the command again" in capsys.readouterr().out


def test_the_last_copy_is_named_as_such(chat_deps, chats, monkeypatch, capsys) -> None:
    chats.listed = False
    monkeypatch.setattr("sys.stdin", Terminal("n\n"))
    assert run(["chat", "delete", "s-side"], chat_deps) == 2
    assert "The local copy may be the only one." in capsys.readouterr().err
    assert chats.cached


def test_a_failed_removal_of_the_local_copy_alone_fails(chat_deps, chats) -> None:
    chats.listed, chats.held = False, True
    assert run(["chat", "delete", "s-side", "--yes"], chat_deps) == 11


def test_a_browser_transport_is_refused(chat_deps, chats) -> None:
    argv = ["--transport", "browser", "chat", "delete", "s-side", "--yes"]
    assert run(argv, chat_deps) == 2
    assert chats.sent == []
