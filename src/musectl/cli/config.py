"""Offline commands for the config file of default settings."""

from __future__ import annotations

import argparse

from musectl.cli import Result
from musectl.domain.settings import SETTINGS, check, check_key


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser("config", help="fix default settings once in a config file")
    commands = group.add_subparsers(dest="config_command", required=True)
    for name, handler, help_text, has_value in (
        ("set", _set, "store a default setting", True),
        ("get", _get, "show the value in force for a setting", False),
        ("unset", _unset, "remove a stored setting", False),
    ):
        leaf = commands.add_parser(name, help=help_text)
        leaf.add_argument("key", help=f"one of {', '.join(SETTINGS)}")
        if has_value:
            leaf.add_argument("value", help="the value to store")
        leaf.add_argument("--json", action="store_true", help="print JSON")
        leaf.set_defaults(offline=handler)
    for name, handler, help_text in (
        ("list", _list, "show every setting, its value and its source"),
        ("path", _path, "print the config file in effect"),
    ):
        leaf = commands.add_parser(name, help=help_text)
        leaf.add_argument("--json", action="store_true", help="print JSON")
        leaf.set_defaults(offline=handler)


def _set(args: argparse.Namespace) -> Result:
    from musectl.adapters.config_file import load, save

    check(args.key, args.value)
    save({**load(), args.key: args.value})
    return Result({"key": args.key, "value": args.value}, f"{args.key} = {args.value}")


def _row(key: str) -> dict[str, object]:
    from musectl.adapters.config_file import effective

    value, source = effective(key)
    return {"key": key, "value": value, "source": source}


def _get(args: argparse.Namespace) -> Result:
    check_key(args.key)
    row = _row(args.key)
    return Result(row, str(row["value"]))


def _unset(args: argparse.Namespace) -> Result:
    from musectl.adapters.config_file import load, save

    check_key(args.key)
    values = load()
    removed = values.pop(args.key, None) is not None
    if removed:
        save(values)
    text = f"Removed {args.key}." if removed else f"{args.key} was not stored."
    return Result({"key": args.key, "removed": removed}, text)


def _list(args: argparse.Namespace) -> Result:
    rows = [{**_row(key), "allowed": list(s.allowed)} for key, s in SETTINGS.items()]
    text = "\n".join(f"{r['key']} = {r['value']} ({r['source']})" for r in rows)
    return Result({"settings": rows}, text)


def _path(args: argparse.Namespace) -> Result:
    from musectl.adapters.config_file import config_path

    path = str(config_path())
    return Result({"path": path}, path)
