"""Offline commands for viewing and clearing local generation history."""

from __future__ import annotations

import argparse
import json

from musectl.application.ports import History
from musectl.cli import Result
from musectl.domain.generation_record import generation_record
from musectl.domain.problem import invalid_input


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser("history", help="view or clear local generation history")
    commands = group.add_subparsers(dest="history_command", required=True)
    listing = commands.add_parser("list", help="list recent generation runs")
    listing.add_argument(
        "--limit", type=int, default=20, help="maximum records to show (default: 20)"
    )
    listing.add_argument(
        "--failed", action="store_true", help="show only failed and interrupted runs"
    )
    listing.add_argument("--json", action="store_true", help="print JSON")
    listing.set_defaults(offline=_list)
    show = commands.add_parser("show", help="show the full record of one run")
    show.add_argument("id", type=int, help="run id, as `history list` prints it")
    show.add_argument("--json", action="store_true", help="print JSON on one line")
    show.set_defaults(offline=_show)
    clear = commands.add_parser("clear", help="clear local generation history")
    clear.add_argument("--yes", action="store_true", help="confirm deletion of history")
    clear.add_argument("--json", action="store_true", help="print JSON")
    clear.set_defaults(offline=_clear)


def _history() -> History:
    from musectl import configurator

    return configurator.history()


def _list(args: argparse.Namespace) -> Result:
    return list_runs(_history(), args.limit, args.failed)


def list_runs(history: History, limit: int, failed_only: bool) -> Result:
    """What ``history list`` prints, from any history."""
    if limit < 0:
        raise invalid_input("history limit must be non-negative")
    records = history.runs(limit, failed_only)
    rows = [
        {
            "id": r.id,
            "started_at": r.started_at.isoformat(),
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "status": r.status,
            "command": r.command,
            "prompt": r.prompt,
            "prompt_sha256": r.prompt_sha256,
            "source": r.source,
            "problem_type": r.problem_type,
            "detail": r.detail,
            "path": r.path,
            "format": r.format,
            "bytes": r.bytes,
            "width": r.width,
            "height": r.height,
            "duration_seconds": r.duration_seconds,
            "elapsed_seconds": r.elapsed_seconds,
            "usage_before": r.usage_before,
            "usage_after": r.usage_after,
        }
        for r in records
    ]
    text = (
        "\n".join(
            f"{r['id']} {r['status']} {r['command']} {r['path'] or ''}".rstrip()
            for r in rows
        )
        or "No history."
    )
    return Result({"runs": rows}, text)


def _show(args: argparse.Namespace) -> Result:
    return show_run(_history(), args.id)


def show_run(history: History, run_id: int) -> Result:
    """What ``history show`` prints, from any history."""
    run = history.get(run_id)
    if run is None:
        raise invalid_input(f"there is no run {run_id}; see `musectl history list`")
    if run.status == "running":
        raise invalid_input(f"run {run_id} has not ended yet, so it has no record")
    record = generation_record(run)
    return Result(record, json.dumps(record, indent=2))


def _clear(args: argparse.Namespace) -> Result:
    if not args.yes:
        raise invalid_input("history clear requires --yes")
    count = _history().clear()
    return Result({"cleared": count}, f"Cleared {count} history entries.")
