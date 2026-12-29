"""``musectl tasks list|runs``: read the account's scheduled tasks and their runs."""

from __future__ import annotations

import argparse

from musectl import account
from musectl.cli import Deps, Result
from musectl.cli._account_output import account_port, iso_text, leaf, line, listing

_RUNS_DEFAULT = 20


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``tasks`` group."""
    tasks = sub.add_parser("tasks", help="read the account's scheduled tasks")
    commands = tasks.add_subparsers(dest="tasks_command", required=True)
    leaf(commands, "list", "list scheduled tasks", _list)
    runs = leaf(commands, "runs", "list runs of scheduled tasks", _runs)
    runs.add_argument(
        "--task", metavar="ID", help="only this task: an id from `musectl tasks list`"
    )
    runs.add_argument(
        "--limit",
        type=int,
        default=_RUNS_DEFAULT,
        metavar="N",
        help=f"maximum runs, 1 to {account.RUNS_MAX} (default: {_RUNS_DEFAULT})",
    )


async def _list(_args: argparse.Namespace, deps: Deps) -> Result:
    found = await account_port(deps).tasks()
    state = {True: "enabled", False: "disabled", None: None}
    lines = [
        line(
            t.id,
            state[t.enabled],
            iso_text(t.next_run_at),
            _cadence(t.cadence),
            t.timezone,
            t.title,
        )
        for t in found
    ]
    return listing("tasks", found, lines)


async def _runs(args: argparse.Namespace, deps: Deps) -> Result:
    found = await account.list_task_runs(account_port(deps), args.task, args.limit)
    lines = [
        line(
            r.id,
            r.status,
            iso_text(r.scheduled_for),
            r.task_id,
            r.error_text or r.result_summary,
        )
        for r in found
    ]
    return listing("runs", found, lines)


def _cadence(cadence: account.Cadence | None) -> str | None:
    if cadence is None:
        return None
    if cadence.kind == "daily" and cadence.time:
        return f"daily {cadence.time}"
    if cadence.kind == "interval" and cadence.interval_seconds is not None:
        return f"every {cadence.interval_seconds} s"
    return cadence.kind
