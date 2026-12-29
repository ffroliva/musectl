"""The reads and the port they need."""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from typing import Protocol

from musectl.account._model import (
    Connector,
    ConnectorAccount,
    Goal,
    Goals,
    ItemId,
    Task,
    TaskRun,
)
from musectl.domain.problem import invalid_input

RUNS_MAX = 100


class AccountPort(Protocol):
    """Reads of the account. Every failure is a MuseProblem."""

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
    ) -> tuple[ConnectorAccount, ...] | None:
        """The linked accounts, or ``None`` when the connector has a single account."""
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
    return tuple(c for c in found if not connected or c.state == "connected")


async def show_connector(
    port: AccountPort, connector: str
) -> tuple[Connector, tuple[ConnectorAccount, ...] | None]:
    """The connector, and its accounts when it can hold several."""
    wanted = ItemId.parse(connector)
    async with port.session():
        found = await port.connector(wanted)
        if not found.supports_multiple_accounts:
            return found, None
        return found, await port.connector_accounts(wanted)
