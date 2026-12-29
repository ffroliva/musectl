"""``musectl tasks list|runs|pause|resume``: the account's scheduled tasks."""

from __future__ import annotations

import argparse
import json

from musectl import account
from musectl.cli import Deps, Result, confirm
from musectl.cli._account_output import (
    account_port,
    fields,
    iso_text,
    leaf,
    line,
    listing,
)

_RUNS_DEFAULT = 20


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``tasks`` group."""
    tasks = sub.add_parser(
        "tasks", help="list, pause and resume the account's scheduled tasks"
    )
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
    for name, text in (
        ("pause", "pause a scheduled task"),
        ("resume", "resume a paused task"),
    ):
        change = leaf(commands, name, text, _change)
        change.add_argument("id", metavar="ID", help="an id from `musectl tasks list`")
        change.add_argument(
            "-y", "--yes", action="store_true", help="do not ask before the change"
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


async def _change(args: argparse.Namespace, deps: Deps) -> Result:
    verb = args.tasks_command
    resume = verb == "resume"

    def ask(task: account.Task) -> None:
        effect = (
            "It runs on its schedule again."
            if resume
            else "It stays off in Muse until it is resumed."
        )
        # Muse's text stays quoted on its own line, so that it cannot imitate the question.
        title = (
            "none"
            if task.title is None
            else json.dumps(line(task.title), ensure_ascii=False)
        )
        confirm(
            args,
            f"Title: {title}\n{verb.capitalize()} task {line(args.id)}? {effect}",
            unasked=f"tasks {verb} changes the account; confirm with --yes",
            declined="not confirmed; nothing was changed",
        )

    task, changed = await account.set_task_enabled(
        account_port(deps), args.id, resume, ask
    )
    state = "on" if resume else "paused"
    return Result(
        {"task": fields(task), "changed": changed},
        f"Task {line(task.id)} is {'' if changed else 'already '}{state}.",
        transport="noise",
    )


def _cadence(cadence: account.Cadence | None) -> str | None:
    if cadence is None:
        return None
    if cadence.kind == "daily" and cadence.time:
        return f"daily {cadence.time}"
    if cadence.kind == "interval" and cadence.interval_seconds is not None:
        return f"every {cadence.interval_seconds} s"
    return cadence.kind
