"""Synchronize Muse Feed and read its local copy."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime
from pathlib import Path

from musectl.application import feed as use_cases
from musectl.cli import Deps, Result, transport_source
from musectl.domain.feed import render_markdown
from musectl.domain.problem import invalid_input
from musectl.domain.transport import Capability, Transport, engines_for


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser("feed", help="sync and read the Muse Feed")
    commands = group.add_subparsers(dest="feed_command", required=True)
    sync = commands.add_parser("sync", help="copy the Feed into the local cache")
    sync.add_argument("--json", action="store_true", help="print JSON")
    sync.add_argument(
        "--timezone", type=_timezone, help="IANA timezone for the Feed request"
    )
    sync.set_defaults(handler=_sync)
    show = commands.add_parser("show", help="show cached Feed items")
    show.add_argument("--since", help="include items on or after this date")
    show.add_argument("--limit", type=int, default=20, help="maximum items, 1 to 200")
    show.add_argument("--json", action="store_true", help="print JSON")
    show.add_argument("--out-file", type=Path, help="write output to a new file")
    show.set_defaults(offline=_show)


def _cache(deps: Deps):
    if deps.cache is None:
        raise invalid_input("the local cache is not available")
    return deps.cache()


async def _sync(args: argparse.Namespace, deps: Deps) -> Result:
    engines_for(
        Capability.READ_FEED, Transport(deps.transport), source=transport_source(deps)
    )
    if deps.feed is None:
        raise invalid_input("Feed sync needs the Noise transport")
    timezone = args.timezone or _default_timezone()
    outcome = await use_cases.sync_feed(deps.feed, _cache(deps), timezone)
    return Result(
        {"new": outcome.new, "updated": outcome.updated, "total": outcome.total},
        f"Synced {outcome.total} Feed items ({outcome.new} new, {outcome.updated} updated).",
        transport="noise",
    )


def _show(args: argparse.Namespace) -> Result:
    if not 1 <= args.limit <= 200:
        raise invalid_input("feed limit must be between 1 and 200")
    try:
        since = datetime.fromisoformat(args.since) if args.since else None
    except ValueError:
        raise invalid_input("since must be an ISO date or datetime") from None
    from musectl.adapters.history_sqlite import history_policy
    from musectl.adapters.session_store import default_home
    from musectl.adapters.sqlite.conversations import CacheStore

    items = use_cases.show_feed(
        CacheStore(default_home() / "cache.db", history_policy()), since, args.limit
    )
    objects = [
        {
            "id": i.id,
            "kind": i.kind,
            "title": i.title,
            "text": i.text,
            "created_at": i.created_at.isoformat(),
            "updated_at": i.updated_at.isoformat() if i.updated_at else None,
            "media": [{"kind": m.kind, "name": m.name} for m in i.media],
        }
        for i in items
    ]
    body = (
        json.dumps({"items": objects}, ensure_ascii=False)
        if args.json
        else render_markdown(items)
    )
    if args.out_file:
        try:
            with args.out_file.open("x", encoding="utf-8") as stream:
                stream.write(body)
        except FileExistsError:
            raise invalid_input("output file already exists") from None
        except OSError:
            raise invalid_input("output file could not be written") from None
        body = f"Wrote {args.out_file}"
    data: dict[str, object] = {"items": objects}
    if args.out_file:
        data = {"message": body}
    return Result(data, body, transport="cache")


_IANA_DIGIT_ZONES = frozenset({"EST5EDT", "CST6CDT", "MST7MDT", "PST8PDT"})


def _timezone(value: str) -> str:
    segment = r"[A-Za-z0-9_+-]{1,30}"
    if not re.fullmatch(rf"(?:UTC|{segment}(?:/{segment}){{0,2}})", value, re.ASCII):
        raise argparse.ArgumentTypeError("timezone must be an IANA name")
    return value


def _default_timezone() -> str:
    value = os.environ.get("TZ", "UTC")
    try:
        checked = _timezone(value)
    except argparse.ArgumentTypeError:
        return "UTC"
    if (
        "/" not in checked
        and checked not in _IANA_DIGIT_ZONES
        and re.search(r"[0-9+-]", checked)
    ):
        return "UTC"
    return checked
