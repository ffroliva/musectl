"""Offline commands for viewing and controlling local usage telemetry."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

from musectl.cli import Result

if TYPE_CHECKING:
    from musectl.adapters.telemetry_sqlite import SqliteTelemetry

_JSON_HELP = "print JSON"


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``telemetry`` group."""
    group = sub.add_parser(
        "telemetry", help="view or configure local usage telemetry counters"
    )
    commands = group.add_subparsers(dest="telemetry_command", required=True)

    status = commands.add_parser("status", help="show local telemetry status")
    status.add_argument("--json", action="store_true", help=_JSON_HELP)
    status.set_defaults(offline=_status)

    show = commands.add_parser("show", help="show weekly local telemetry counters")
    show.add_argument(
        "--weeks",
        type=int,
        default=4,
        metavar="N",
        help="maximum recent ISO weeks to show (default: 4)",
    )
    show.add_argument("--json", action="store_true", help=_JSON_HELP)
    show.set_defaults(offline=_show)

    enable = commands.add_parser("on", help="enable local usage telemetry")
    enable.add_argument("--json", action="store_true", help=_JSON_HELP)
    enable.set_defaults(offline=_on)

    disable = commands.add_parser("off", help="disable local usage telemetry")
    disable.add_argument(
        "--delete",
        action="store_true",
        help="also delete telemetry.db and its WAL/SHM files",
    )
    disable.add_argument("--json", action="store_true", help=_JSON_HELP)
    disable.set_defaults(offline=_off)


def _store() -> SqliteTelemetry:
    from musectl.adapters.session_store import default_home
    from musectl.adapters.telemetry_sqlite import SqliteTelemetry

    return SqliteTelemetry(default_home())


def _status(args: argparse.Namespace) -> Result:
    store = _store()
    status = store.status()
    weeks = store.weeks_stored()
    if status.enabled:
        state = "enabled"
    elif status.reason == "sentinel":
        state = "disabled (sentinel: telemetry.off)"
    else:
        state = f"disabled ({status.reason})"
    data: dict[str, object] = {
        "status": "ok",
        "enabled": status.enabled,
        "reason": status.reason,
        "database": str(store.db_path),
        "weeks_stored": weeks,
    }
    text = "\n".join(
        [
            f"Telemetry: {state}",
            f"Database:  {store.db_path}",
            f"Weeks:     {weeks}",
        ]
    )
    return Result(data, text)


def _show(args: argparse.Namespace) -> Result:
    store = _store()
    grouped = store.counters(args.weeks)
    lines: list[str] = []
    for week, metrics in grouped.items():
        lines.append(week)
        for metric, entries in metrics.items():
            lines.append(f"  {metric}")
            for key, count in entries.items():
                lines.append(f"    {key}: {count}")
    text = "\n".join(lines) or "No telemetry recorded."
    return Result({"status": "ok", "weeks": grouped}, text)


def _on(args: argparse.Namespace) -> Result:
    store = _store()
    removed, status = store.enable()
    if status.enabled:
        text = "Local telemetry enabled."
    elif removed:
        text = (
            "Removed telemetry opt-out file, but telemetry remains disabled "
            f"by {status.reason}."
        )
    else:
        text = (
            f"Local telemetry remains disabled by {status.reason}; unset it to enable."
        )
    data: dict[str, object] = {
        "status": "ok",
        "enabled": status.enabled,
        "reason": status.reason,
        "removed_sentinel": removed,
    }
    return Result(data, text)


def _off(args: argparse.Namespace) -> Result:
    store = _store()
    deleted, status = store.disable(delete=args.delete)
    if args.delete:
        text = (
            "Local telemetry disabled and database deleted."
            if deleted
            else "Local telemetry disabled; no database found."
        )
    else:
        text = "Local telemetry disabled."
    data: dict[str, object] = {
        "status": "ok",
        "enabled": status.enabled,
        "reason": status.reason,
        "deleted": deleted,
    }
    return Result(data, text)
