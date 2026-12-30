"""The reads and the port they need."""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol

from musectl.account._model import (
    Approvals,
    Connector,
    ConnectorAccount,
    ConnectorDetails,
    Goal,
    Goals,
    ItemId,
    Task,
    TaskRun,
)
from musectl.domain.problem import (
    PROBLEM_BASE,
    MuseProblem,
    invalid_input,
    not_found,
    protocol_changed,
)
from musectl.domain.transport import FALLBACK_SLUGS

RUNS_MAX = 100
_STATES = {"connected", "disconnected"}  # the observed ones, OKF-015
_UNREADABLE = {*FALLBACK_SLUGS, not_found.slug}


class AccountPort(Protocol):
    """The account's items in Muse. Every failure is a MuseProblem."""

    async def approvals(self, now: datetime) -> Approvals:
        """The requests that wait for the user at ``now``."""
        ...

    async def goals(self) -> Goals: ...

    async def goal(self, goal: ItemId) -> Goal: ...

    async def tasks(self) -> tuple[Task, ...]: ...

    async def task_runs(
        self, task: ItemId | None, limit: int
    ) -> tuple[TaskRun, ...]: ...

    async def connectors(self) -> tuple[Connector, ...]: ...

    async def connector(self, connector: ItemId) -> Connector: ...

    async def connector_accounts(
        self, connector: ItemId
    ) -> tuple[ConnectorAccount, ...]: ...

    async def send_task_enabled(self, task: ItemId, enabled: bool) -> None:
        """Ask Muse once to resume or pause ``task``.

        ``NotSent`` only when nothing was sent. A return does not mean that the task changed.
        """
        ...

    def session(self) -> AbstractAsyncContextManager[object]:
        """One connection for the reads made inside."""
        ...


async def show_goal(port: AccountPort, goal: str) -> Goal:
    return await port.goal(ItemId.parse(goal))


async def list_task_runs(
    port: AccountPort, task: str | None, limit: int
) -> tuple[TaskRun, ...]:
    if not 1 <= limit <= RUNS_MAX:
        raise invalid_input(f"--limit must be between 1 and {RUNS_MAX}")
    wanted = None if task is None else ItemId.parse(task)
    return (await port.task_runs(wanted, limit))[:limit]


async def list_connectors(
    port: AccountPort, *, connected: bool
) -> tuple[Connector, ...]:
    found = await port.connectors()
    if not connected:
        return found
    kept = tuple(c for c in found if c.state == "connected")
    if not kept and any(c.state not in _STATES for c in found):
        raise protocol_changed("Muse gives a connector no known state")
    return kept


async def show_connector(port: AccountPort, connector: str) -> ConnectorDetails:
    """The connector, and its accounts unless it holds a single one.

    A list of accounts that Muse cannot give, or gives in an unexpected form, does not
    hide the connector. A refusal, such as a rate limit, ends the command.
    """
    wanted = ItemId.parse(connector)
    async with port.session():
        found = await port.connector(wanted)
        if found.supports_multiple_accounts is False:
            return ConnectorDetails(found, None)
        try:
            return ConnectorDetails(found, await port.connector_accounts(wanted))
        except MuseProblem as error:
            if error.problem.type.removeprefix(PROBLEM_BASE) not in _UNREADABLE:
                raise
            return ConnectorDetails(found, None, accounts_unreadable=True)
