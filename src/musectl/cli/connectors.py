"""``musectl connectors list|show``: read the account's connectors and their linked accounts."""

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
    """Add the ``connectors`` group."""
    connectors = sub.add_parser("connectors", help="read the account's connectors")
    commands = connectors.add_subparsers(dest="connectors_command", required=True)
    every = leaf(commands, "list", "list connectors", _list)
    every.add_argument(
        "--connected", action="store_true", help="only connectors that are connected"
    )
    show = leaf(commands, "show", "show one connector and its accounts", _show)
    show.add_argument(
        "id", metavar="ID", help="connector id from `musectl connectors list`"
    )


async def _list(args: argparse.Namespace, deps: Deps) -> Result:
    found = await account.list_connectors(account_port(deps), connected=args.connected)
    lines = [
        line(c.id, c.state, c.name, "needs sign-in" if c.needs_reauth else "")
        for c in found
    ]
    return listing("connectors", found, lines)


async def _show(args: argparse.Namespace, deps: Deps) -> Result:
    shown = await account.show_connector(account_port(deps), args.id)
    accounts = shown.accounts
    data = fields(shown.connector)
    data["accounts"] = None if accounts is None else [fields(a) for a in accounts]
    result = details(data, accounts=_accounts(shown))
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
