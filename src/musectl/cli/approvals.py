"""``musectl approvals list``: what Muse waits for the user to allow or refuse."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from musectl.cli import Deps, Result
from musectl.cli._account_output import account_port, iso_text, leaf, line, listing


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``approvals`` group."""
    approvals = sub.add_parser(
        "approvals", help="read what waits for your approval in Muse"
    )
    commands = approvals.add_subparsers(dest="approvals_command", required=True)
    shown = leaf(commands, "list", "list the requests that wait for your answer", _list)
    shown.description = (
        "List what Muse waits for you to allow or refuse. This command answers nothing: "
        "answer in the Muse app or on muse.ai."
    )


async def _list(_args: argparse.Namespace, deps: Deps) -> Result:
    found = await account_port(deps).approvals(datetime.now(UTC))
    lines = [
        line(a.id, iso_text(a.expires_at), a.title, a.question) for a in found.items
    ]
    if not lines and not found.unknown:  # an unknown status may be a waiting one
        lines.append("Nothing is waiting for your approval.")
    if found.expired:
        lines.append(f"Left out, expired: {found.expired}")
    if found.unknown:
        statuses = ", ".join(sorted(set(found.unknown)))
        lines.append(line(f"Left out, unknown status: {len(found.unknown)}", statuses))
    result = listing("approvals", found.items, lines)
    result.data["left_out"] = found.expired + len(found.unknown)
    return result
