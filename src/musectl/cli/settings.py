"""``musectl settings``: read and change the settings of the Muse account."""

from __future__ import annotations

import argparse
from dataclasses import asdict

from musectl.cli import Deps, Result, require_transport
from musectl.domain.account_settings import SETTABLE, parse_change
from musectl.domain.terminal import terminal_safe
from musectl.domain.transport import Capability


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser(
        "settings", help="read or change the Muse account's settings"
    )
    leaves = group.add_subparsers(dest="settings_command", required=True)
    leaf = leaves.add_parser("show", help="print the settings; changes nothing")
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(handler=_show)
    leaf = leaves.add_parser("set", help="change one setting and read it back")
    leaf.add_argument("name", metavar="NAME", help=f"one of: {', '.join(SETTABLE)}")
    leaf.add_argument(
        "value",
        metavar="VALUE",
        help="the new value; a voice exactly as `musectl voice list` prints it",
    )
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(handler=_set)


async def _show(args: argparse.Namespace, deps: Deps) -> Result:
    require_transport(deps, Capability.READ_SETTINGS)
    settings = await deps.gateway.read_account_settings()
    data: dict[str, object] = {**asdict(settings), "unread": list(settings.unread)}
    rows = {
        name: value for name, value in asdict(settings).items() if name != "browser"
    } | {f"browser.{name}": value for name, value in settings.browser.items()}
    return Result(data, "\n".join(_line(k, v) for k, v in rows.items()))


async def _set(args: argparse.Namespace, deps: Deps) -> Result:
    change = parse_change(args.name, args.value)
    require_transport(deps, Capability.CHANGE_SETTINGS)
    old = await deps.gateway.change_account_setting(change)
    changed = old != change.value
    data = {"name": change.name, "old": old, "new": change.value, "changed": changed}
    if not changed:
        return Result(data, f"{change.name} is already {_shown(old)}")
    return Result(data, f"{change.name}: {_shown(old)} -> {_shown(change.value)}")


def _line(name: str, value: str | bool | None) -> str:
    return f"{name + ':':<27}{_shown(value)}"


def _shown(value: str | bool | None) -> str:
    if value is None:
        return "unread"
    if isinstance(value, bool):
        return "on" if value else "off"
    return terminal_safe(value)
