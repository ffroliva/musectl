"""Pausing and resuming a task: one send at most, and only a read-back counts as success."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import pytest

from musectl.account import AccountReader, Task, set_task_enabled
from musectl.domain.problem import (
    MuseProblem,
    NotSent,
    busy,
    interrupted,
    invalid_input,
    network,
    not_found,
    not_logged_in,
    protocol_changed,
    rate_limited,
    unexpected,
    write_unconfirmed,
)


def _task(
    id: str = "frost", enabled: bool | None = True, pausable: bool | None = True
) -> Task:
    return Task(id, "Frost check", "task", enabled, pausable, None, None, None, None)


class Port:
    """Answers each read of the tasks in turn, and records every send."""

    def __init__(
        self, *lists: Sequence[Task] | BaseException, send: BaseException | None = None
    ) -> None:
        self.lists = list(lists)
        self.failure = send
        self.sent: list[tuple[str, bool]] = []
        self.asked: list[Task] = []

    async def tasks(self) -> tuple[Task, ...]:
        found = self.lists.pop(0)
        if isinstance(found, BaseException):
            raise found
        return tuple(found)

    async def send_task_enabled(self, task: Any, enabled: bool) -> None:
        self.sent.append((task.value, enabled))
        if self.failure is not None:
            raise self.failure

    def set(self, enabled: bool, task: str = "frost", confirm: Any = None) -> Any:
        port: Any = self
        change = set_task_enabled(port, task, enabled, confirm or self.asked.append)
        return asyncio.run(change)

    def fail(self, slug: str, enabled: bool = False, **kwargs: Any) -> MuseProblem:
        with pytest.raises(MuseProblem) as raised:
            self.set(enabled, **kwargs)
        assert raised.value.problem.type.rpartition("#")[2] == slug
        return raised.value


ON, OFF = _task(), _task(enabled=False)
OTHER = _task("water")


@pytest.mark.parametrize("enabled", [True, False])
def test_a_change_is_sent_once_and_read_back(enabled: bool) -> None:
    before, after = _task(enabled=not enabled), _task(enabled=enabled)
    port = Port([OTHER, before], [after, OTHER])
    assert port.set(enabled) == (after, True)
    assert (port.sent, port.asked, port.lists) == ([("frost", enabled)], [before], [])


@pytest.mark.parametrize("enabled", [True, False])
def test_a_task_already_in_the_wanted_state_is_unchanged(enabled: bool) -> None:
    same = _task(enabled=enabled, pausable=False)
    port = Port([same])
    assert port.set(enabled) == (same, False)
    assert (port.sent, port.asked) == ([], [])


@pytest.mark.parametrize(
    ("listed", "slug"),
    [
        ([], "not-found"),
        ([OTHER], "not-found"),
        ([ON, OTHER, ON], "protocol-changed"),
        ([ON, OFF], "protocol-changed"),
        ([_task(enabled=None)], "protocol-changed"),
        ([_task(pausable=False)], "invalid-input"),
        (network.not_sent("no connection"), "network"),
        (rate_limited("slow down"), "rate-limited"),
    ],
    ids=["none", "other", "double", "both", "unknown", "unpausable", "down", "limit"],
)
def test_nothing_is_sent_when_the_task_cannot_be_paused(listed: Any, slug: str) -> None:
    port = Port(listed)
    port.fail(slug)
    assert (port.sent, port.asked, port.lists) == ([], [], [])


def test_an_unsafe_id_is_refused_before_the_tasks_are_read() -> None:
    port = Port([ON])
    port.fail("invalid-input", task="a/b")
    assert (port.sent, len(port.lists)) == ([], 1)


def test_a_task_whose_pausable_is_missing_can_be_paused() -> None:
    port = Port([_task(pausable=None)], [_task(enabled=False, pausable=None)])
    assert port.set(False)[1] is True
    assert port.sent == [("frost", False)]


def test_pausable_does_not_matter_for_resume() -> None:
    port = Port([_task(enabled=False, pausable=False)], [ON])
    assert port.set(True) == (ON, True)


def test_nothing_is_sent_without_confirmation() -> None:
    def refuse(_task: Task) -> None:
        raise invalid_input("not confirmed")

    port = Port([ON])
    port.fail("invalid-input", confirm=refuse)
    assert port.sent == []


def test_not_sent_by_the_send_itself_passes_through() -> None:
    failure = network.not_sent("no connection")
    port = Port([ON], [OFF], send=failure)
    assert port.fail("network") is failure
    assert (len(port.sent), len(port.lists)) == (1, 1)  # and nothing is read back


SENT_FAILURES = [
    write_unconfirmed("HTTP status 404"),
    protocol_changed("Muse returned an encoded response"),
    busy("busy"),
    network("closed"),
    rate_limited("budget used up"),
    unexpected("other"),
    interrupted("interrupted"),
]


@pytest.mark.parametrize("failure", SENT_FAILURES, ids=lambda f: f.problem.title)
def test_a_failed_send_is_a_success_only_if_the_new_state_is_read_back(
    failure: MuseProblem,
) -> None:
    port = Port([ON], [OFF], send=failure)
    assert port.set(False) == (OFF, True)
    assert (len(port.sent), port.lists) == (1, [])
    port = Port([ON], [ON], [OFF], send=failure)
    ended = port.fail("write-unconfirmed")
    assert failure.problem.detail in ended.problem.detail
    assert (len(port.sent), len(port.lists)) == (1, 1)  # one read-back, no second send


@pytest.mark.parametrize(
    "read_back",
    [
        [ON],
        [],
        [OTHER],
        [OFF, OFF],
        [_task(enabled=None)],
        network("closed"),
        protocol_changed("no list"),
        not_logged_in("signed out"),
        rate_limited("slow down"),
        busy("busy"),
        not_found("moved"),
        network.not_sent("no connection"),
        protocol_changed.not_sent("page changed"),
    ],
    ids=[
        "old state",
        "gone",
        "other",
        "double",
        "unknown",
        "network",
        "protocol-changed",
        "not-logged-in",
        "rate-limited",
        "busy",
        "not-found",
        "network not sent",
        "protocol-changed not sent",
    ],
)
@pytest.mark.parametrize("failure", [None, network("closed")], ids=["sent", "failed"])
def test_anything_but_the_wanted_state_read_back_is_unconfirmed(
    read_back: Any, failure: MuseProblem | None
) -> None:
    port = Port([ON], read_back, [OFF], send=failure)
    ended = port.fail("write-unconfirmed")
    assert not isinstance(ended, NotSent)
    assert (len(port.sent), len(port.lists)) == (1, 1)


@pytest.mark.parametrize("stop", [KeyboardInterrupt, asyncio.CancelledError])
def test_an_interrupted_send_is_not_followed_by_a_read(
    stop: type[BaseException],
) -> None:
    port = Port([ON], [OFF], send=stop())
    with pytest.raises(stop):
        port.set(False)
    assert (len(port.sent), len(port.lists)) == (1, 1)


@pytest.mark.parametrize(("enabled", "verb"), [(True, "resume"), (False, "pause")])
def test_the_reader_names_the_task_and_the_change(enabled: bool, verb: str) -> None:
    from musectl.account._model import ItemId

    written: list[tuple[str, str]] = []

    class Source:
        async def write(self, name: str, *, suffix: str = "") -> None:
            written.append((name, suffix))

    source: Any = Source()
    change = AccountReader(source).send_task_enabled(ItemId.parse("frost ?a"), enabled)
    asyncio.run(change)
    assert written == [("task_change", f"/frost%20%3Fa/{verb}")]
