"""``musectl update``: upgrade musectl and its Chromium."""

from __future__ import annotations

import argparse

from musectl import updates
from musectl.cli import Result


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``update``."""
    leaf = sub.add_parser(
        "update", help="upgrade musectl and its Chromium (uv tool installs)"
    )
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(offline=_update)  # needs no gateway


def _update(_args: argparse.Namespace) -> Result:
    done = updates.update()
    if done.changed:
        text = f"Updated musectl {done.before} to {done.after}"
    elif done.unpin:
        text = (
            f"musectl {done.after} is the newest version that this copy allows: it was "
            "installed with a version limit. For the newest stable release run "
            f"`{done.unpin}`, then `musectl update`"
        )
    else:
        text = f"musectl {done.after} is the newest version that uv installs here"
    data: dict[str, object] = {
        "status": "ok",
        "from": done.before,
        "to": done.after,
        "updated": done.changed,
        "unpin": done.unpin,
    }
    return Result(data, text)
