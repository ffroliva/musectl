"""``musectl goals list|show``: read the account's goals."""

from __future__ import annotations

import argparse

from musectl import account
from musectl.cli import Deps, Result
from musectl.cli._account_output import (
    account_port,
    details,
    fields,
    leaf,
    line,
    listing,
)


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``goals`` group."""
    goals = sub.add_parser("goals", help="read the account's goals")
    commands = goals.add_subparsers(dest="goals_command", required=True)
    leaf(commands, "list", "list goals", _list)
    show = leaf(commands, "show", "show one goal", _show)
    show.add_argument("id", metavar="ID", help="goal id from `musectl goals list`")


async def _list(_args: argparse.Namespace, deps: Deps) -> Result:
    found = await account_port(deps).goals()
    lines = [line(g.id, g.status, g.title, g.summary) for g in found.items]
    if found.truncated:
        lines.append("Muse has more goals than this list.")
    result = listing("goals", found.items, lines)
    result.data["truncated"] = found.truncated
    return result


async def _show(args: argparse.Namespace, deps: Deps) -> Result:
    return details(fields(await account.show_goal(account_port(deps), args.id)))
