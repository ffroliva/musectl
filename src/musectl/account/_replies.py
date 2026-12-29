"""``AccountPort`` over Muse's JSON replies.

A reply without its list, or an entry without an id, is ``protocol_changed``. Any other
field that is absent or has another type is ``None``, and unknown fields are ignored.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote

from musectl.account._model import (
    Cadence,
    Connector,
    ConnectorAccount,
    Goal,
    Goals,
    ItemId,
    Task,
    TaskRun,
)
from musectl.domain.problem import (
    PROBLEM_BASE,
    MuseProblem,
    not_found,
    protocol_changed,
)
from musectl.domain.terminal import terminal_safe

# A larger number is in milliseconds: as seconds it is past the year 5000.
_SECONDS_MAX = 1e11


class JsonReads(Protocol):
    async def read_json(
        self, name: str, params: Mapping[str, object] | None = None, *, suffix: str = ""
    ) -> object: ...

    def session(self) -> AbstractAsyncContextManager[object]: ...


class AccountReader:
    def __init__(self, source: JsonReads) -> None:
        self._source = source

    def session(self) -> AbstractAsyncContextManager[object]:
        return self._source.session()

    async def goals(self) -> Goals:
        reply = await self._source.read_json("goals")
        items = tuple(_goal(e) for e in _entries(reply, "goals"))
        return Goals(items, _flag(_part(_body(reply), "pagination"), "has_next_page"))

    async def goal(self, goal: ItemId) -> Goal:
        body = _body(await self._source.read_json("goals", suffix=_segment(goal)))
        return _goal(_object(body.get("goal")))

    async def tasks(self) -> tuple[Task, ...]:
        reply = await self._source.read_json("tasks")
        return tuple(_task(e) for e in _entries(reply, "schedules"))

    async def task_runs(self, task: ItemId | None, limit: int) -> tuple[TaskRun, ...]:
        params: dict[str, object] = {"limit": limit}
        if task is not None:
            params["job_id"] = task.value
        reply = await self._source.read_json("task_runs", params)
        return tuple(_run(e) for e in _entries(reply, "runs"))

    async def connectors(self) -> tuple[Connector, ...]:
        reply = await self._source.read_json("connectors")
        return tuple(_connector(e) for e in _entries(reply, "connectors"))

    async def connector(self, connector: ItemId) -> Connector:
        suffix = _segment(connector)
        return _connector(
            _body(await self._source.read_json("connectors", suffix=suffix))
        )

    async def connector_accounts(
        self, connector: ItemId
    ) -> tuple[ConnectorAccount, ...] | None:
        suffix = _segment(connector) + "/accounts"
        try:
            reply = await self._source.read_json("connectors", suffix=suffix)
        except MuseProblem as error:
            if error.problem.type == PROBLEM_BASE + not_found.slug:
                return None
            raise
        return tuple(
            ConnectorAccount(_id(e, "account_id"), _text(e, "display_name"))
            for e in _entries(reply, "accounts")
        )


def _segment(item: ItemId) -> str:
    return "/" + quote(item.value, safe="")


def _object(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise protocol_changed("account reply has an unexpected shape")
    return value


def _body(payload: object) -> dict[str, Any]:
    """The ``result`` of an ``{"ok", "result"}`` reply."""
    body = _object(payload)
    if body.get("ok") is not True:
        raise protocol_changed("account reply is not marked ok")
    return _object(body.get("result"))


def _part(entry: dict[str, Any], key: str) -> dict[str, Any]:
    """An optional object; empty when absent."""
    value = entry.get(key)
    return value if isinstance(value, dict) else {}


def _entries(payload: object, key: str) -> list[dict[str, Any]]:
    entries = _body(payload).get(key)
    if not isinstance(entries, list):
        raise protocol_changed(f"account reply has no {key} list")
    return [_object(entry) for entry in entries]


def _id(entry: dict[str, Any], key: str) -> str:
    if found := (_text(entry, key) or "").strip():
        return found
    raise protocol_changed(f"account reply has an entry without {key}")


def _text(entry: dict[str, Any], key: str) -> str | None:
    value = entry.get(key)
    return terminal_safe(value, 100_000) if isinstance(value, str) else None


def _flag(entry: dict[str, Any], key: str) -> bool | None:
    value = entry.get(key)
    return value if isinstance(value, bool) else None


def _time(entry: dict[str, Any], key: str) -> datetime | None:
    value = entry.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    try:
        seconds = value / 1000 if value > _SECONDS_MAX else value
        return datetime.fromtimestamp(seconds, UTC)
    except (ValueError, OSError, OverflowError):
        return None


def _goal(entry: dict[str, Any]) -> Goal:
    return Goal(
        _id(entry, "goal_id"),
        _text(entry, "title"),
        _text(entry, "status"),
        _text(entry, "summary"),
        _text(entry, "description"),
        _text(entry, "last_activity_at"),
    )


def _cadence(entry: dict[str, Any]) -> Cadence | None:
    kind = _text(entry, "kind")
    if kind is None:
        return None
    seconds = entry.get("interval_seconds")
    whole = isinstance(seconds, int) and not isinstance(seconds, bool)
    return Cadence(kind, seconds if whole else None, _text(entry, "time"))


def _task(entry: dict[str, Any]) -> Task:
    return Task(
        _id(entry, "id"),
        _text(entry, "title"),
        _text(entry, "mode"),
        _flag(entry, "enabled"),
        _flag(entry, "pausable"),
        _text(entry, "schedule_key"),
        _cadence(_part(entry, "cadence")),
        _text(entry, "timezone"),
        _time(entry, "next_run_at_utc"),
    )


def _run(entry: dict[str, Any]) -> TaskRun:
    return TaskRun(
        _id(entry, "run_id"),
        _text(entry, "job_id"),
        _text(entry, "status"),
        _text(entry, "trigger_reason"),
        _time(entry, "scheduled_for_utc"),
        _text(entry, "result_summary"),
        _text(entry, "error_text"),
    )


def _connector(entry: dict[str, Any]) -> Connector:
    return Connector(
        _id(entry, "id"),
        _text(entry, "name"),
        _text(entry, "state"),
        _flag(entry, "needs_reauth"),
        _flag(entry, "supports_multiple_accounts"),
        _flag(entry, "is_custom"),
        _text(entry, "management_kind"),
        _text(entry, "description"),
    )
