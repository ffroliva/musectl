"""``musectl goals|tasks|connectors``: read what Muse keeps for the account; changes nothing."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime
from typing import Any

from musectl import account
from musectl.cli import Deps, Result, require_transport
from musectl.domain.problem import invalid_input
from musectl.domain.terminal import terminal_safe
from musectl.domain.transport import Capability

_RUNS_DEFAULT = 20


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``goals``, ``tasks`` and ``connectors`` groups."""
    goals = sub.add_parser("goals", help="read the account's goals")
    commands = goals.add_subparsers(dest="goals_command", required=True)
    _leaf(commands, "list", "list goals", _goals)
    show = _leaf(commands, "show", "show one goal", _goal)
    show.add_argument("id", metavar="ID", help="goal id from `musectl goals list`")

    tasks = sub.add_parser("tasks", help="read the account's scheduled tasks")
    commands = tasks.add_subparsers(dest="tasks_command", required=True)
    _leaf(commands, "list", "list scheduled tasks", _tasks)
    runs = _leaf(commands, "runs", "list runs of scheduled tasks", _runs)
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

    connectors = sub.add_parser("connectors", help="read the account's connectors")
    commands = connectors.add_subparsers(dest="connectors_command", required=True)
    listing = _leaf(commands, "list", "list connectors", _connectors)
    listing.add_argument(
        "--connected", action="store_true", help="only connectors that are connected"
    )
    show = _leaf(commands, "show", "show one connector and its accounts", _connector)
    show.add_argument(
        "id", metavar="ID", help="connector id from `musectl connectors list`"
    )


def _leaf(commands: Any, name: str, text: str, handler: Any) -> argparse.ArgumentParser:
    leaf = commands.add_parser(name, help=text)
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(handler=handler)
    return leaf


def _port(deps: Deps) -> account.AccountPort:
    require_transport(deps, Capability.READ_ACCOUNT_ITEMS)
    if deps.account is None:
        raise invalid_input("this command needs the Noise transport")
    return deps.account


async def _goals(_args: argparse.Namespace, deps: Deps) -> Result:
    found = await _port(deps).goals()
    lines = [_line(g.id, g.status, g.title, g.summary) for g in found.items]
    if found.truncated:
        lines.append("Muse has more goals than this list.")
    result = _listing("goals", found.items, lines)
    result.data["truncated"] = found.truncated
    return result


async def _goal(args: argparse.Namespace, deps: Deps) -> Result:
    return _details(_data(await account.show_goal(_port(deps), args.id)))


async def _tasks(_args: argparse.Namespace, deps: Deps) -> Result:
    found = await _port(deps).tasks()
    state = {True: "enabled", False: "disabled", None: None}
    lines = [
        _line(
            t.id,
            state[t.enabled],
            _date(t.next_run_at),
            _cadence(t.cadence),
            t.timezone,
            t.title,
        )
        for t in found
    ]
    return _listing("tasks", found, lines)


async def _runs(args: argparse.Namespace, deps: Deps) -> Result:
    found = await account.list_task_runs(_port(deps), args.task, args.limit)
    lines = [
        _line(
            r.id,
            r.status,
            _date(r.scheduled_for),
            r.task_id,
            r.error_text or r.result_summary,
        )
        for r in found
    ]
    return _listing("runs", found, lines)


async def _connectors(args: argparse.Namespace, deps: Deps) -> Result:
    found = await account.list_connectors(_port(deps), connected=args.connected)
    lines = [
        _line(c.id, c.state, c.name, "needs sign-in" if c.needs_reauth else "")
        for c in found
    ]
    return _listing("connectors", found, lines)


async def _connector(args: argparse.Namespace, deps: Deps) -> Result:
    shown = await account.show_connector(_port(deps), args.id)
    accounts = shown.accounts
    data = _data(shown.connector)
    data["accounts"] = None if accounts is None else [_data(a) for a in accounts]
    result = _details(data, accounts=_accounts(shown))
    result.data["accounts_unreadable"] = shown.accounts_unreadable
    return result


def _accounts(shown: account.ConnectorDetails) -> str | None:
    if shown.accounts_unreadable:
        return "could not be read"
    if shown.accounts is None:
        return None
    return ", ".join(map(_account, shown.accounts)) or "none"


def _account(linked: account.ConnectorAccount) -> str:
    state = {True: " connected", False: " not connected", None: ""}[linked.connected]
    sign_in = " needs sign-in" if linked.needs_reauth else ""
    return f"{linked.id} {linked.name or '-'}{state}{sign_in}"


def _cadence(cadence: account.Cadence | None) -> str | None:
    if cadence is None:
        return None
    if cadence.kind == "daily" and cadence.time:
        return f"daily {cadence.time}"
    if cadence.kind == "interval" and cadence.interval_seconds is not None:
        return f"every {cadence.interval_seconds} s"
    return cadence.kind


def _date(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _data(item: Any) -> dict[str, object]:
    return {
        key: _date(value) if isinstance(value, datetime) else value
        for key, value in asdict(item).items()
    }


def _line(*parts: str | None) -> str:
    """The parts on one line; ``-`` where Muse did not say."""
    cells = ("-" if part is None else part for part in parts)
    return " ".join(_flat(cell) for cell in cells).rstrip()


def _flat(text: str, longest: int = 500) -> str:
    return terminal_safe(text.replace("\n", " "), longest, single_line=True)


def _whole(value: object) -> str:
    """A field of a single item, never cut."""
    if value is None or isinstance(value, bool):
        return {True: "yes", False: "no", None: "-"}[value]
    return _flat(str(value), len(str(value)))


def _listing(name: str, found: tuple[Any, ...], lines: list[str]) -> Result:
    data: dict[str, object] = {name: [_data(item) for item in found]}
    return Result(data, "\n".join(lines) or f"No {name}.", transport="noise")


def _details(data: dict[str, object], **printed: str | None) -> Result:
    """One ``name: value`` line per field; ``printed`` replaces the text of a value."""
    lines = [f"{key}: {_whole(value)}" for key, value in {**data, **printed}.items()]
    return Result(data, "\n".join(lines), transport="noise")
