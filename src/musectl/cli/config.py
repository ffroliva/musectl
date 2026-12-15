"""Offline commands to read and change the settings kept in `.env` files."""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING

from musectl.cli import Result
from musectl.domain.problem import invalid_input
from musectl.domain.settings import SETTINGS, check_settable, lookup

if TYPE_CHECKING:
    from musectl.adapters.config_store import Entry


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser(
        "config", help="read and change settings in the .env files musectl loads"
    )
    commands = group.add_subparsers(dest="config_command", required=True)

    listing = commands.add_parser("list", help="list the settings in use")
    listing.add_argument(
        "--show-origin", action="store_true", help="prefix each setting with its source"
    )
    listing.add_argument(
        "--all", action="store_true", help="include keys left at their default"
    )
    listing.set_defaults(offline=_list)

    get = commands.add_parser("get", help="print the value in use for a key")
    get.add_argument("key", help=f"one of {', '.join(SETTINGS)}")
    get.add_argument(
        "--show-origin", action="store_true", help="prefix the value with its source"
    )
    get.set_defaults(offline=_get)

    set_ = commands.add_parser("set", help="set a key in <home>/.env or ./.env")
    set_.add_argument("key", help=f"one of {', '.join(SETTINGS)}")
    set_.add_argument("value", nargs="?", help="the value; omit it to be asked")
    set_.add_argument(
        "--local",
        action="store_true",
        help="write ./.env, or the file named by --env-file",
    )
    set_.add_argument(
        "--stdin",
        action="store_true",
        dest="from_stdin",
        help="read the value from stdin",
    )
    set_.set_defaults(offline=_set)

    unset = commands.add_parser("unset", help="remove a key from <home>/.env or ./.env")
    unset.add_argument("key", help=f"one of {', '.join(SETTINGS)}")
    unset.add_argument("--local", action="store_true", help="remove it from ./.env")
    unset.set_defaults(offline=_unset)

    path = commands.add_parser("path", help="print the file `config set` writes")
    path.add_argument("--local", action="store_true", help="print ./.env")
    path.set_defaults(offline=_path)

    for leaf in (listing, get, set_, unset, path):
        leaf.add_argument("--json", action="store_true", help="print JSON")


def _row(e: Entry, *, show_origin: bool) -> dict[str, object]:
    out: dict[str, object] = {
        "key": e.key,
        "state": e.state,
        "value": e.value,
        "effective": e.effective,
    }
    if show_origin:
        out.update(origin=e.origin, path=e.path, note=e.note)
    return out


def _where(e: Entry) -> str:
    return e.path or e.origin


def _list(args: argparse.Namespace) -> Result:
    from musectl.adapters import config_store as store

    found = store.entries(include_unset=args.all)
    unknown = store.unknown_keys()
    home_path, local_path = store.paths()
    data: dict[str, object] = {
        "schema": 1,
        "paths": {"home": str(home_path), "local": str(local_path)},
        "settings": [_row(e, show_origin=args.show_origin) for e in found],
        "unknown": [{"key": k, "path": p} for k, p in unknown],
    }
    lines = []
    for e in found:
        shown = e.value if e.state == "set" else e.effective
        line = f"{e.key}={shown or ''}"
        lines.append(f"{_where(e)}\t{line}" if args.show_origin else line)
        if e.note:
            print(f"{e.key}: {e.note}", file=sys.stderr)
    if unknown:
        lines += ["", "unknown:", *(f"  {k}\t{p}" for k, p in unknown)]
    if found or unknown:
        lines.append("")
    set_keys = sum(e.state == "set" for e in found)
    defaults = len(SETTINGS) - set_keys
    count = (
        f"{set_keys} {'key' if set_keys == 1 else 'keys'} set, {len(unknown)} unknown; "
        f"{defaults} {'key uses its default' if defaults == 1 else 'keys use their defaults'}"
    )
    lines.append(count if args.all else f"{count} (musectl config list --all)")
    return Result(data, "\n".join(lines))


def _get(args: argparse.Namespace) -> Result:
    from musectl.adapters import config_store as store

    e = store.entry(args.key)
    if e.note:
        print(f"note: {e.note}", file=sys.stderr)
    data = _row(e, show_origin=True)
    if e.effective is None:  # like `git config --get`; --json always exits 0
        return Result(data, "", exit_code=0 if args.json else 1)
    return Result(
        data, f"{_where(e)}\t{e.effective}" if args.show_origin else e.effective
    )


def _read_value(args: argparse.Namespace, key: str) -> str:
    if args.value is not None:
        if args.from_stdin:
            raise invalid_input("give VALUE or --stdin, not both")
        return str(args.value)
    if args.from_stdin:
        try:
            text = sys.stdin.buffer.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise invalid_input("--stdin must be UTF-8 text") from None
        text = (
            text.removesuffix("\r\n")
            if text.endswith("\r\n")
            else text.removesuffix("\n")
        )
        if not text:
            raise invalid_input(
                f"--stdin sent no value; to remove {key}, run `musectl config unset {key}`"
            )
        return text
    if sys.stdin.isatty():
        return input(f"{key}: ")
    raise invalid_input(f"no value for {key}: give VALUE, or pipe it in with --stdin")


def _warn(warnings: list[str]) -> None:
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)


def _set(args: argparse.Namespace) -> Result:
    from musectl.adapters import config_store as store

    setting = check_settable(
        args.key, local=args.local
    )  # refused before a value is asked
    raw = _read_value(args, setting.key)
    _warn(store.set_value(setting.key, raw, local=args.local))
    return Result({"key": setting.key, "value": raw}, "")


def _unset(args: argparse.Namespace) -> Result:
    from musectl.adapters import config_store as store

    if lookup(args.key) is not None:
        removed, warnings = store.unset_value(args.key, local=args.local)
        _warn(warnings)
        return Result({"key": args.key.upper(), "removed": removed}, "")
    key, path = store.unset_unknown(args.key, local=args.local)
    return Result({"key": key, "path": str(path)}, f"removed {key} from {path}")


def _path(args: argparse.Namespace) -> Result:
    from musectl.adapters import config_store as store
    from musectl.adapters.dotenv_file import read_local

    home_path, local_path = store.paths()
    read_local()  # a bad or missing local file exits 2
    chosen = str(local_path if args.local else home_path)
    return Result({"path": chosen}, chosen)
