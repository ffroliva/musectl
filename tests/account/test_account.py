"""Goals, tasks and connectors: reply parsing, id refusal and the two-step connector read."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest

from musectl.account import (
    AccountReader,
    Cadence,
    Connector,
    ConnectorAccount,
    Goal,
    Goals,
    Task,
    TaskRun,
    list_connectors,
    list_task_runs,
    show_connector,
    show_goal,
)
from musectl.domain.problem import (
    MuseProblem,
    network,
    not_found,
    protocol_changed,
    rate_limited,
)


class Source:
    """Answers each request, keyed by route name and suffix, and records them all."""

    def __init__(
        self, replies: Mapping[tuple[str, str], object], raw: tuple[str, ...] = ()
    ) -> None:
        self.replies = replies
        self.raw = raw  # the routes whose reply is not put in the envelope
        self.requests: list[tuple[str, object, str]] = []
        self.sessions = 0

    async def read_json(
        self, name: str, params: Mapping[str, object] | None = None, *, suffix: str = ""
    ) -> object:
        self.requests.append((name, params, suffix))
        reply = self.replies[name, suffix]
        if isinstance(reply, Exception):
            raise reply
        return reply if name in self.raw else {"ok": True, "result": reply}

    async def write(self, name: str, *, suffix: str = "") -> None:
        raise AssertionError(f"a read sent the change {name}{suffix}")

    @asynccontextmanager
    async def session(self) -> AsyncIterator[object]:
        self.sessions += 1
        yield self


def _read(name: str, payload: object, *, raw: bool = False) -> Any:
    reader = AccountReader(Source({(name, ""): payload}, (name,) if raw else ()))
    if name == "goals":
        return asyncio.run(reader.goals()).items
    if name == "tasks":
        return asyncio.run(reader.tasks())
    if name == "task_runs":
        return asyncio.run(list_task_runs(reader, None, 20))
    return asyncio.run(list_connectors(reader, connected=False))


# Route name: the list key, the id key, one full entry, and what it is read as.
CASES: dict[str, tuple[str, str, dict[str, object], object]] = {
    "goals": (
        "goals",
        "goal_id",
        {
            "goal_id": "goal-a",
            "title": "Plant\u202e a \x1b[31mhedge",
            "status": "active",
            "summary": "Along the north side",
            "description": "Dig\nthen plant",
            "last_activity_at": "2027-01-15T08:00:00Z",
        },
        Goal(
            "goal-a",
            "Plant a hedge",
            "active",
            "Along the north side",
            "Dig\nthen plant",
            "2027-01-15T08:00:00Z",
        ),
    ),
    "tasks": (
        "schedules",
        "id",
        {
            "id": "task-a",
            "title": "Frost check",
            "mode": "task",
            "enabled": False,
            "pausable": True,
            "schedule_key": "0 6 * * *",
            "cadence": {"kind": "daily", "time": "06:00", "surprise": 1},
            "timezone": "Europe/Oslo",
            "next_run_at_utc": 1_800_000_000,
        },
        Task(
            "task-a",
            "Frost check",
            "task",
            False,
            True,
            "0 6 * * *",
            Cadence("daily", None, "06:00"),
            "Europe/Oslo",
            datetime(2027, 1, 15, 8, tzinfo=UTC),
        ),
    ),
    "task_runs": (
        "runs",
        "run_id",
        {
            "run_id": "run-a",
            "job_id": "task-a",
            "status": "failed",
            "trigger_reason": "scheduled",
            "scheduled_for_utc": 1_800_000_000,
            "result_summary": "No reading",
            "error_text": "The sensor was off",
        },
        TaskRun(
            "run-a",
            "task-a",
            "failed",
            "scheduled",
            datetime(2027, 1, 15, 8, tzinfo=UTC),
            "No reading",
            "The sensor was off",
        ),
    ),
    "connectors": (
        "connectors",
        "id",
        {
            "id": "shed",
            "name": "Garden shed",
            "state": "connected",
            "needs_reauth": False,
            "supports_multiple_accounts": True,
            "is_custom": False,
            "management_kind": "managed",
            "description": "Reads the shed sensors",
        },
        Connector(
            "shed",
            "Garden shed",
            "connected",
            False,
            True,
            False,
            "managed",
            "Reads the shed sensors",
        ),
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_a_full_reply_is_read_and_unknown_fields_are_ignored(name: str) -> None:
    key, _, entry, expected = CASES[name]
    payload = {key: [entry | {"surprise": {"new": 1}}], "surprise": True}
    assert _read(name, payload) == (expected,)


@pytest.mark.parametrize("name", CASES)
def test_missing_and_wrongly_typed_optional_fields_are_unknown(name: str) -> None:
    key, ident, entry, _ = CASES[name]
    (minimal,) = _read(name, {key: [{ident: "x"}]})
    values = list(vars(minimal).values())
    assert values == ["x"] + [None] * (len(values) - 1)
    wrong = {field: ["wrong"] for field in entry} | {ident: "x"}
    assert _read(name, {key: [wrong]}) == (minimal,)


@pytest.mark.parametrize("name", CASES)
def test_an_empty_list_is_no_failure(name: str) -> None:
    assert _read(name, {CASES[name][0]: []}) == ()


@pytest.mark.parametrize("name", CASES)
def test_a_reply_without_its_list_or_an_id_is_protocol_changed(name: str) -> None:
    key, ident, _, _ = CASES[name]
    good = {ident: "x"}
    for payload in (
        None,
        [],
        {},
        {key: None},
        {key: {}},
        {key: ["x"]},
        {key: [good, {"title": "PRIVATE"}]},
        {key: [{ident: 7}]},
        {key: [{ident: " "}]},
    ):
        with pytest.raises(MuseProblem) as raised:
            _read(name, payload)
        problem = raised.value.problem
        assert problem.type.endswith("#protocol-changed"), payload
        assert "PRIVATE" not in problem.detail
    for reply in (None, {key: [good]}, {"ok": False, "result": {key: [good]}}):
        with pytest.raises(MuseProblem) as raised:
            _read(name, reply, raw=True)
        assert raised.value.problem.type.endswith("#protocol-changed"), reply


@pytest.mark.parametrize(
    ("pagination", "truncated"),
    [
        ({"has_next_page": True}, True),
        ({"has_next_page": False}, False),
        ({"has_next_page": "yes"}, None),
        ({}, None),
        (None, None),
    ],
)
def test_goals_say_whether_muse_holds_more(
    pagination: object, truncated: bool | None
) -> None:
    source = Source({("goals", ""): {"goals": [], "pagination": pagination}})
    assert asyncio.run(AccountReader(source).goals()) == Goals((), truncated)


@pytest.mark.parametrize(
    ("cadence", "expected"),
    [
        (
            {"kind": "interval", "interval_seconds": 900},
            Cadence("interval", 900, None),
        ),
        (
            {"kind": "interval", "interval_seconds": True},
            Cadence("interval", None, None),
        ),
        ({"kind": "lunar", "phase": "full"}, Cadence("lunar", None, None)),
        ({"time": "06:00"}, None),
        ("daily", None),
    ],
)
def test_a_cadence_keeps_its_kind_and_known_values(
    cadence: object, expected: Cadence | None
) -> None:
    (task,) = _read("tasks", {"schedules": [{"id": "x", "cadence": cadence}]})
    assert task.cadence == expected


@pytest.mark.parametrize(
    "stamp",
    [
        True,
        "1800000000",
        1.8e9,
        1_800_000_000_000,
        0,
        -5,
        float("nan"),
        float("inf"),
        10**30,
        10**400,
    ],
    ids=lambda stamp: str(type(stamp)) + repr(stamp)[:9],
)
def test_an_unusable_time_is_unknown(stamp: object) -> None:
    (task,) = _read("tasks", {"schedules": [{"id": "x", "next_run_at_utc": stamp}]})
    assert task.next_run_at is None


def test_one_goal_is_read_by_its_encoded_id() -> None:
    goal = {"goal_id": "a b?c#d%", "title": "Prune"}
    source = Source({("goals", "/a%20b%3Fc%23d%25"): {"goal": goal}})
    shown = asyncio.run(show_goal(AccountReader(source), "a b?c#d%"))
    assert (shown.id, shown.title) == ("a b?c#d%", "Prune")


@pytest.mark.parametrize("reply", [{"goal": {"title": "x"}}, {"goal": None}, {}])
def test_one_goal_without_an_id_is_protocol_changed(reply: object) -> None:
    reader = AccountReader(Source({("goals", "/g"): reply}))
    read = show_goal(reader, "g")
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(read)
    assert raised.value.problem.type.endswith("#protocol-changed")


@pytest.mark.parametrize(
    "bad",
    ["", "  ", "a/b", "..", ".", "a..b", "a\nb", "a\x00", "a\x7f", "\u202eb", "\udc80"],
    ids=ascii,
)
def test_an_unsafe_id_is_refused_before_anything_is_sent(bad: str) -> None:
    source = Source({})
    reader = AccountReader(source)
    for read in (
        show_goal(reader, bad),
        show_connector(reader, bad),
        list_task_runs(reader, bad, 20),
    ):
        with pytest.raises(MuseProblem) as raised:
            asyncio.run(read)
        assert raised.value.problem.type.endswith("#invalid-input")
    assert (source.requests, source.sessions) == ([], 0)


def test_task_runs_are_limited_and_filtered_by_task() -> None:
    source = Source({("task_runs", ""): {"runs": [{"run_id": "1"}, {"run_id": "2"}]}})
    reader = AccountReader(source)
    assert [r.id for r in asyncio.run(list_task_runs(reader, "task a", 1))] == ["1"]
    asyncio.run(list_task_runs(reader, None, 100))
    assert [params for _, params, _ in source.requests] == [
        {"limit": 1, "job_id": "task a"},
        {"limit": 100},
    ]
    for limit in (0, 101):
        read = list_task_runs(reader, None, limit)
        with pytest.raises(MuseProblem) as raised:
            asyncio.run(read)
        assert raised.value.problem.type.endswith("#invalid-input")
    assert len(source.requests) == 2


def test_only_connected_connectors() -> None:
    entries = [
        {"id": "a", "state": "connected"},
        {"id": "b", "state": "disconnected"},
        {"id": "c"},
    ]
    reader = AccountReader(Source({("connectors", ""): {"connectors": entries}}))
    assert [c.id for c in asyncio.run(list_connectors(reader, connected=True))] == ["a"]


@pytest.mark.parametrize("other", [{}, {"state": "disconnected"}])
@pytest.mark.parametrize("changed", [{"status": "connected"}, {"state": "linked"}])
def test_connectors_without_a_known_state_are_not_an_empty_list(changed, other) -> None:
    reply = {"connectors": [{"id": "a", **changed}, {"id": "b", **other}]}
    reader = AccountReader(Source({("connectors", ""): reply}))
    read = list_connectors(reader, connected=True)
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(read)
    assert raised.value.problem.type.endswith("#protocol-changed")
    assert len(asyncio.run(list_connectors(reader, connected=False))) == 2


@pytest.mark.parametrize("entries", [[], [{"id": "a", "state": "disconnected"}]])
def test_an_account_can_have_no_connected_connector(entries) -> None:
    reader = AccountReader(Source({("connectors", ""): {"connectors": entries}}))
    assert asyncio.run(list_connectors(reader, connected=True)) == ()


def _connector(multiple: object, accounts: object = None) -> tuple[Source, Any]:
    source = Source(
        {
            ("connectors", "/shed"): {
                "id": "shed",
                "supports_multiple_accounts": multiple,
            },
            ("connectors", "/shed/accounts"): accounts,
        }
    )
    return source, show_connector(AccountReader(source), "shed")


def test_accounts_are_read_over_the_same_session() -> None:
    north = {
        "account_id": "one",
        "display_name": "North",
        "connected": True,
        "needs_reauth": False,
    }
    source, read = _connector(True, {"accounts": [north, {"account_id": "two"}]})
    shown = asyncio.run(read)
    assert shown.accounts == (
        ConnectorAccount("one", "North", True, False),
        ConnectorAccount("two", None, None, None),
    )
    assert shown.accounts_unreadable is False
    assert (len(source.requests), source.sessions) == (2, 1)


@pytest.mark.parametrize("multiple", [None, "yes", 1])
def test_accounts_are_read_when_it_is_unknown_if_there_are_several(
    multiple: object,
) -> None:
    _, read = _connector(multiple, {"accounts": [{"account_id": "one"}]})
    shown = asyncio.run(read)
    assert shown.accounts == (ConnectorAccount("one", None, None, None),)


def test_accounts_are_not_read_for_a_connector_with_a_single_account() -> None:
    source, read = _connector(False)
    shown = asyncio.run(read)
    assert (shown.connector.id, shown.accounts) == ("shed", None)
    assert shown.accounts_unreadable is False
    assert len(source.requests) == 1


@pytest.mark.parametrize(
    "reply",
    [
        {},
        {"accounts": [{"display_name": "x"}]},
        protocol_changed("bad JSON"),
        network("HTTP status 500"),
        not_found("HTTP status 404"),
    ],
)
def test_unreadable_accounts_keep_the_connector(reply: object) -> None:
    _, read = _connector(True, reply)
    shown = asyncio.run(read)
    assert shown.connector.id == "shed"
    assert (shown.accounts, shown.accounts_unreadable) == (None, True)


def test_another_failure_of_the_accounts_read_is_a_failure() -> None:
    _, read = _connector(True, rate_limited("HTTP status 429"))
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(read)
    assert raised.value.problem.type.endswith("#rate-limited")


def test_a_connector_that_does_not_exist_is_a_failure() -> None:
    absent = Source({("connectors", "/shed"): not_found("HTTP status 404")})
    read = show_connector(AccountReader(absent), "shed")
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(read)
    assert raised.value.problem.type.endswith("#not-found")
