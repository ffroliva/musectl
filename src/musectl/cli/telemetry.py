"""Offline commands for viewing and controlling local usage telemetry."""

from __future__ import annotations

import argparse
import json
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
    from musectl.adapters.telemetry_upload import upload_disabled_reason

    store = _store()
    status = store.status()
    weeks = store.weeks_stored()
    upload_reason = upload_disabled_reason(store.home)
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
        "upload": upload_reason is None,
        "upload_reason": upload_reason or "enabled",
    }
    text = "\n".join(
        [
            f"Telemetry: {state}",
            f"Database:  {store.db_path}",
            f"Weeks:     {weeks}",
            f"Upload:    {'on' if upload_reason is None else f'off ({upload_reason})'}",
        ]
    )
    return Result(data, text)


def _counter_text(grouped: dict[str, dict[str, dict[str, int]]]) -> str:
    lines: list[str] = []
    for week, metrics in grouped.items():
        lines.append(week)
        for metric, entries in metrics.items():
            lines.append(f"  {metric}")
            lines.extend(f"    {key}: {count}" for key, count in entries.items())
    return "\n".join(lines) or "No telemetry recorded."


def _report_text(
    report: dict[str, object] | None,
    reason: str | None,
    preview: dict[str, object] | None,
) -> str:
    if report is not None:
        return f"\nNext report:\n{json.dumps(report, indent=2)}"
    if reason is None:
        return "\nNo report is due for upload."
    text = f"\nNo report will be sent: {reason}."
    if preview is not None:
        text += (
            "\nPreview: a report like this will be sent only after `musectl telemetry on`,"
            " for weeks that start after it:\n"
            f"{json.dumps(preview, indent=2)}"
        )
    return text


def _show(args: argparse.Namespace) -> Result:
    import sqlite3
    from datetime import UTC, datetime

    from musectl.adapters.telemetry_upload import (
        CONSENT_REASON,
        next_report,
        upload_disabled_reason,
    )
    from musectl.domain.problem import invalid_input

    store = _store()
    grouped = store.counters(args.weeks)
    reason = upload_disabled_reason(store.home)
    now = datetime.now(UTC)
    try:
        report = next_report(store.home, now)
        # Shown so the report can be read before agreeing; the sender still waits.
        preview = (
            next_report(store.home, now, ignore_consent=True)
            if reason == CONSENT_REASON
            else None
        )
    except (sqlite3.Error, ValueError):
        raise invalid_input(
            "telemetry.db could not be read, so no report can be read from it"
        ) from None
    text = _counter_text(grouped) + _report_text(report, reason, preview)
    data: dict[str, object] = {
        "status": "ok",
        "weeks": grouped,
        "next_report": report,
        "upload_reason": reason or "enabled",
    }
    if preview is not None:
        data["preview_before_consent"] = preview
    return Result(data, text)


def _on(args: argparse.Namespace) -> Result:
    import sqlite3

    from musectl.adapters.telemetry_upload import give_consent, restart_upload_window
    from musectl.domain.problem import busy, invalid_input

    store = _store()
    # The opt-out file goes last, so a failure before it leaves telemetry off.
    try:
        restart_upload_window(store.home)
        consent = give_consent(store.home)
    except sqlite3.OperationalError as error:
        if "locked" in str(error) or "busy" in str(error):
            raise busy("telemetry.db is in use by another musectl process") from None
        raise invalid_input("telemetry.db could not be updated") from None
    except (sqlite3.Error, OSError):
        raise invalid_input("telemetry.db could not be updated") from None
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
        "consent_recorded": consent,
    }
    if consent:
        text += " Upload consent recorded."
    return Result(data, text)


def _off(args: argparse.Namespace) -> Result:
    from musectl.adapters.telemetry_upload import withdraw_consent

    store = _store()
    deleted, status = store.disable(delete=args.delete)
    withdraw_consent(store.home)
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
