"""``musectl credits``: plan usage and token balance."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict

from musectl.cli import Deps, Result, require_transport
from musectl.domain.transport import Capability


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    leaf = sub.add_parser("credits", help="show Muse plan usage and token balance")
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(handler=_credits)


async def _credits(args: argparse.Namespace, deps: Deps) -> Result:
    require_transport(deps, Capability.READ_USAGE)
    usage = await deps.gateway.read_usage()
    return Result(
        json.loads(json.dumps(asdict(usage), default=lambda d: d.isoformat())),
        "\n".join(
            [
                f"Plan:              {usage.plan}",
                f"Weekly usage:      {usage.percent_used}% used ({usage.quota_status})",
                f"Resets:            {usage.resets_at:%Y-%m-%d %H:%M} UTC",
                f"Additional tokens: {usage.topup_label or 'none'}",
            ]
        ),
    )
