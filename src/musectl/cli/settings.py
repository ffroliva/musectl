"""``musectl settings show``: the Muse account's settings, read only."""

from __future__ import annotations

import argparse
from dataclasses import asdict

from musectl.cli import Deps, Result, require_transport
from musectl.domain.terminal import terminal_safe
from musectl.domain.transport import Capability


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser("settings", help="read the Muse account's settings")
    leaves = group.add_subparsers(dest="settings_command", required=True)
    leaf = leaves.add_parser("show", help="print the settings; changes nothing")
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(handler=_show)


async def _show(args: argparse.Namespace, deps: Deps) -> Result:
    require_transport(deps, Capability.READ_SETTINGS)
    settings = await deps.gateway.read_account_settings()
    data: dict[str, object] = {**asdict(settings), "unread": list(settings.unread)}
    rows = {
        name: value for name, value in asdict(settings).items() if name != "browser"
    } | {f"browser.{name}": value for name, value in settings.browser.items()}
    return Result(data, "\n".join(_line(k, v) for k, v in rows.items()))


def _line(name: str, value: str | bool | None) -> str:
    if value is None:
        shown = "unread"
    elif isinstance(value, bool):
        shown = "on" if value else "off"
    else:
        shown = terminal_safe(value)
    return f"{name + ':':<27}{shown}"
