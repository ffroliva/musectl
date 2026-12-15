"""Synchronize Muse Feed and read its local copy."""

import argparse
import json
from datetime import datetime
from pathlib import Path

from musectl.application import feed as use_cases
from musectl.cli import Deps, Result
from musectl.domain.problem import invalid_input


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    group = sub.add_parser("feed", help="sync and read the Muse Feed")
    commands = group.add_subparsers(dest="feed_command", required=True)
    sync = commands.add_parser("sync", help="copy the Feed into the local cache")
    sync.add_argument("--json", action="store_true", help="print JSON")
    sync.set_defaults(handler=_sync)
    show = commands.add_parser("show", help="show cached Feed items")
    show.add_argument("--since", help="include items on or after this date")
    show.add_argument("--limit", type=int, default=20, help="maximum items, 1 to 200")
    show.add_argument("--json", action="store_true", help="print JSON")
    show.add_argument("-o", "--output", type=Path, help="write output to a new file")
    show.set_defaults(offline=_show)


def _cache(deps: Deps):
    if deps.cache is None:
        raise invalid_input("the local cache is not available")
    return deps.cache()


async def _sync(args: argparse.Namespace, deps: Deps) -> Result:
    if deps.transport == "browser":
        raise invalid_input("feed sync needs the Noise transport")
    if deps.feed is None:
        raise invalid_input("Feed sync needs the Noise transport")
    zone = datetime.now().astimezone().tzinfo
    timezone = getattr(zone, "key", None) or "UTC"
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
    if since and len(args.since) == 10:
        since = since.replace(hour=0)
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
    from musectl.domain.feed import render_markdown

    body = (
        json.dumps(objects, ensure_ascii=False) if args.json else render_markdown(items)
    )
    if args.output:
        try:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(body)
        except FileExistsError:
            raise invalid_input("output file already exists") from None
        except OSError:
            raise invalid_input("output file could not be written") from None
    return Result({"items": objects}, body, transport="cache")
