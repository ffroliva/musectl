"""One deletion at most, and only the list read afterwards decides what happened."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest

from musectl.application.chat_delete import Deletion, LocalCopy, delete_conversation
from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    ConversationSummary,
    DeleteReply,
)
from musectl.domain.problem import (
    MuseProblem,
    NotSent,
    busy,
    invalid_input,
    network,
    protocol_changed,
)

SIDE, MAIN, OTHER = (ConversationId.parse(f"s-{n}") for n in ("side", "main", "other"))
DAY = datetime(2026, 12, 1, tzinfo=UTC)


def _list(*, side: bool = True, main: ConversationId = MAIN, at: datetime = DAY):
    rows = [ConversationRow(ConversationSummary(main, "Main", DAY), primary=True)]
    if side:
        rows.append(ConversationRow(ConversationSummary(SIDE, "Trip", at)))
    return rows


THERE, GONE = _list(), _list(side=False)


class World:
    """Muse, the local copy, the lock and the person; every step goes into ``log``."""

    def __init__(
        self,
        *lists: Any,
        reply: Any = DeleteReply.ACCEPTED,
        accounts: str = "aaaa",
        cached: bool = True,
        cleanup: BaseException | None = None,
        says_no: bool = False,
    ) -> None:
        self.lists, self.reply, self.accounts = list(lists), reply, list(accounts)
        self.cached, self.cleanup, self.says_no = cached, cleanup, says_no
        self.locked = False
        self.log: list[Any] = []

    async def all_conversations(self):
        self.log.append(("list", self.locked))
        found = self.lists.pop(0)
        if isinstance(found, BaseException):
            raise found
        return found

    async def account_key(self) -> str:
        return self.accounts.pop(0)

    async def delete_conversation(self, chat):
        self.log.append(("send", chat, self.locked))
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply

    def holds(self, account, chat) -> bool:
        return self.cached

    def forget(self, account, chat, main) -> None:
        self.log.append(("forget", account, chat, main, self.locked))
        if self.cleanup is not None:
            raise self.cleanup

    @contextmanager
    def lock(self):
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def ask(self, *about: Any) -> None:
        self.log.append(("ask", *about, self.locked))
        if self.says_no:
            raise invalid_input.not_sent("not confirmed")

    def run(self, chat: ConversationId = SIDE) -> Deletion:
        world: Any = self
        return asyncio.run(
            delete_conversation(
                world,
                world,
                chat,
                confirm=self.ask,
                confirm_copy=self.ask,
                lock=self.lock,
            )
        )

    def fails(self, chat: ConversationId = SIDE) -> tuple[str, MuseProblem]:
        with pytest.raises(MuseProblem) as raised:
            self.run(chat)
        return raised.value.problem.type.rsplit("#", 1)[-1], raised.value

    def steps(self) -> list[str]:
        return [entry[0] for entry in self.log]


def test_a_chat_is_deleted_once_and_the_question_waits_without_the_lock():
    world = World(THERE, THERE, GONE)
    assert world.run() == Deletion(True, LocalCopy.REMOVED)
    assert world.log == [
        ("list", False),
        ("ask", THERE[1].summary, False),
        ("list", True),
        ("send", SIDE, True),
        ("list", True),
        ("forget", "a", SIDE, MAIN, True),
    ]
    assert not world.locked


def test_a_lost_answer_is_a_success_when_the_chat_is_gone():
    assert World(THERE, THERE, GONE, reply=network("lost")).run().deleted


def test_a_deleted_chat_without_a_local_copy_says_so():
    world = World(THERE, THERE, GONE, cached=False)
    assert world.run() == Deletion(True, LocalCopy.NONE)
    assert "forget" not in world.steps()


@pytest.mark.parametrize("cleanup", [busy("held"), OSError("disk")])
def test_a_failed_cleanup_never_looks_like_a_failed_deletion(cleanup):
    world = World(THERE, THERE, GONE, cleanup=cleanup)
    assert world.run() == Deletion(True, LocalCopy.REMAINS)


@pytest.mark.parametrize(
    ("after", "reply", "accounts", "slug"),
    [
        (THERE, DeleteReply.CONFLICT, "aaa", "busy"),
        (THERE, DeleteReply.ACCEPTED, "aaa", "write-unconfirmed"),
        (THERE, DeleteReply.REFUSED, "aaa", "write-unconfirmed"),
        (THERE, network("lost"), "aaa", "write-unconfirmed"),
        (GONE, DeleteReply.REFUSED, "aaa", "write-unconfirmed"),
        (GONE, DeleteReply.CONFLICT, "aaa", "write-unconfirmed"),
        (GONE, DeleteReply.ACCEPTED, "aab", "write-unconfirmed"),
        (
            _list(side=False, main=OTHER),
            DeleteReply.ACCEPTED,
            "aaa",
            "write-unconfirmed",
        ),
        (network("down"), DeleteReply.ACCEPTED, "aaa", "write-unconfirmed"),
        (
            network.not_sent("down"),
            DeleteReply.ACCEPTED,
            "aaa",
            "write-unconfirmed",
        ),
        (protocol_changed("no main"), network("lost"), "aaa", "write-unconfirmed"),
    ],
)
def test_anything_short_of_proof_keeps_the_local_copy(after, reply, accounts, slug):
    world = World(THERE, THERE, after, reply=reply, accounts=accounts)
    found, error = world.fails()
    assert found == slug
    assert not isinstance(error, NotSent)
    assert world.steps().count("send") == 1
    assert "forget" not in world.steps()


def test_a_request_that_never_left_keeps_its_own_problem():
    world = World(THERE, THERE, reply=network.not_sent("no connection"))
    found, error = world.fails()
    assert found == "network"
    assert isinstance(error, NotSent)
    assert world.steps() == ["list", "ask", "list", "send"]


@pytest.mark.parametrize(
    ("second", "accounts"),
    [
        (GONE, "aa"),
        (_list(main=OTHER), "aa"),
        (_list(at=datetime(2026, 12, 2, tzinfo=UTC)), "aa"),
        (THERE, "ab"),
    ],
)
def test_a_change_while_the_question_was_open_stops_everything(second, accounts):
    world = World(THERE, second, accounts=accounts)
    assert world.fails()[0] == "invalid-input"
    assert world.steps() == ["list", "ask", "list"]
    assert not world.locked


def test_the_main_chat_is_refused_before_any_question():
    world = World(THERE)
    assert world.fails(MAIN)[0] == "invalid-input"
    assert world.steps() == ["list"]


def test_declining_sends_nothing():
    world = World(THERE, says_no=True)
    assert world.fails()[0] == "invalid-input"
    assert world.steps() == ["list", "ask"]


def test_an_unlisted_chat_loses_only_its_local_copy():
    world = World(GONE)
    assert world.run() == Deletion(False, LocalCopy.REMOVED)
    assert world.steps() == ["list", "ask", "forget"]


def test_an_unlisted_chat_keeps_its_copy_when_declined():
    world = World(GONE, says_no=True)
    assert world.fails()[0] == "invalid-input"
    assert world.steps() == ["list", "ask"]


def test_an_unlisted_chat_without_a_copy_is_not_found():
    world = World(GONE, cached=False)
    assert world.fails()[0] == "not-found"
    assert world.steps() == ["list"]


def test_a_failed_removal_of_the_only_copy_is_a_failure():
    assert World(GONE, cleanup=busy("held")).fails()[0] == "busy"
