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
    Approval,
    Approvals,
    Cadence,
    Connector,
    ConnectorAccount,
    Goal,
    Goals,
    ItemId,
    Task,
    TaskRun,
)
from musectl.domain.library import millis_to_datetime
from musectl.domain.problem import (
    MuseProblem,
    not_found,
    protocol_changed,
)
from musectl.domain.terminal import terminal_safe


class JsonSource(Protocol):
    async def read_json(
        self, name: str, params: Mapping[str, object] | None = None, *, suffix: str = ""
    ) -> object: ...

    async def write(self, name: str, *, suffix: str = "") -> None: ...

    def session(self) -> AbstractAsyncContextManager[object]: ...


class AccountReader:
    def __init__(self, source: JsonSource) -> None:
        self._source = source

    def session(self) -> AbstractAsyncContextManager[object]:
        return self._source.session()

    async def approvals(self, now: datetime) -> Approvals:
        try:
            reply = await self._source.read_json("approvals")
        except MuseProblem as error:
            if error.http_status == 501:
                detail = "Muse answered the list of approvals with HTTP status 501"
                raise not_found(detail) from error
            raise
        return _approvals(_entries(reply, "pending_approvals"), now)

    async def goals(self) -> Goals:
        reply = await self._source.read_json("goals")
        items = tuple(_goal(e) for e in _entries(reply, "goals"))
        return Goals(items, _flag(_part(_body(reply), "pagination"), "has_next_page"))

    async def goal(self, goal: ItemId) -> Goal:
        return _goal(_object(_body(await self._one("goals", goal)).get("goal")))

    async def tasks(self) -> tuple[Task, ...]:
        reply = await self._source.read_json("tasks")
        return tuple(_task(e) for e in _entries(reply, "schedules"))

    async def send_task_enabled(self, task: ItemId, enabled: bool) -> None:
        change = "/resume" if enabled else "/pause"
        await self._source.write("task_change", suffix=_segment(task) + change)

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
        return _connector(_body(await self._one("connectors", connector)))

    async def _one(self, name: str, item: ItemId) -> object:
        """The reply for one id. Muse answers an id in a wrong form with status 400."""
        try:
            return await self._source.read_json(name, suffix=_segment(item))
        except MuseProblem as error:
            if error.http_status == 400:
                detail = "Muse does not accept this id (HTTP status 400)"
                raise not_found(detail) from error
            raise

    async def connector_accounts(
        self, connector: ItemId
    ) -> tuple[ConnectorAccount, ...]:
        suffix = _segment(connector) + "/accounts"
        reply = await self._source.read_json("connectors", suffix=suffix)
        return tuple(
            ConnectorAccount(
                _id(e, "account_id"),
                _text(e, "display_name"),
                _flag(e, "connected"),
                _flag(e, "needs_reauth"),
            )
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


def _whole(entry: dict[str, Any], key: str) -> int | None:
    value = entry.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _time(entry: dict[str, Any], key: str) -> datetime | None:
    """A time that Muse gives in whole seconds."""
    value = _whole(entry, key)
    if value is None or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value, UTC)
    except (ValueError, OSError, OverflowError):
        return None


def _millis(entry: dict[str, Any], key: str) -> datetime | None:
    try:
        return millis_to_datetime(_whole(entry, key) or None)  # 0 is no time
    except ValueError:
        return None


def _approvals(entries: list[dict[str, Any]], now: datetime) -> Approvals:
    """Muse's list can still hold answered and expired requests; only waiting ones are items."""
    waiting: list[Approval] = []
    expired = 0
    unknown: list[str] = []
    for entry in entries:
        item, status = _approval(entry), _text(entry, "status")
        if status == "approved":
            continue
        if status != "pending":
            unknown.append("missing" if status is None else status or "empty")
        elif item.expires_at is not None and item.expires_at <= now:
            expired += 1
        else:
            waiting.append(item)
    if entries and all(_text(entry, "status") is None for entry in entries):
        raise protocol_changed("account reply has approvals without a status")
    waiting.sort(key=lambda a: a.expires_at or datetime.max.replace(tzinfo=UTC))
    return Approvals(tuple(waiting), expired, tuple(unknown))


def _approval(entry: dict[str, Any]) -> Approval:
    # ``payload`` holds what Muse wants to send or do: it is private and is never read.
    shown = _part(entry, "display")
    return Approval(
        _id(entry, "approval_id"),
        _named(shown, "summary_title") or _named(shown, "display_name"),
        _named(_part(shown, "permission_question"), "text"),
        _named(shown, "short_explanation"),
        _millis(entry, "requested_at_ms"),
        _millis(entry, "request_expires_at_ms"),
    )


def _named(entry: dict[str, Any], key: str) -> str | None:
    text = _text(entry, key)
    return text and text.replace("{assistant}", "Muse")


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
    return Cadence(kind, _whole(entry, "interval_seconds"), _text(entry, "time"))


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
