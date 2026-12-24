"""Read-only shape probe for the voice catalog routes the muse.ai page knows.

Run by hand only, on the owner's own signed-in session; never in the test run or CI.
Spends no quota: it sends at most ``MAX_REQUESTS`` GET calls over one Noise connection,
through the guards of ``probe_wave_a_shapes`` (READ routes, GET only, paced, a 401, 403,
429 or 503 stops it). The routes come from ``tools/inspect/inspect_voice_routes.py``.

The output holds shapes and counts only: key names, value types, list lengths, statuses,
the number of entries per gender and per id prefix. Names, descriptions and ids stay in
memory and are discarded.

    uv run python tests/spike/probe_voice_catalog.py --out CATALOG.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import probe_wave_a_shapes as base

from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.mapping import Effect
from musectl.adapters.noise.pacer import Pacer
from musectl.adapters.noise.rpc import Route
from musectl.adapters.session_store import SessionStore
from musectl.configurator import profile_home
from musectl.domain.problem import MuseProblem

ROUTES = {
    "voice_catalog": Route("GET", "/api/voice/catalog", Effect.READ),
    "voice_catalog_filters": Route("GET", "/api/voice/catalog/filters", Effect.READ),
    "voice_available": Route("GET", "/api/voice/available-voices", Effect.READ),
}


def entries(body: Any) -> list[dict[str, Any]]:
    """The first list of objects in ``body``, searched breadth first."""
    queue = [body]
    while queue:
        value = queue.pop(0)
        if (
            isinstance(value, list)
            and value
            and all(isinstance(v, dict) for v in value)
        ):
            return value
        if isinstance(value, dict):
            queue.extend(value.values())
    return []


def _code(value: object) -> str:
    return (
        value
        if isinstance(value, str) and value.isalpha() and len(value) <= 12
        else "<other>"
    )


def counts(items: list[dict[str, Any]]) -> dict[str, Any]:
    keys: Counter[str] = Counter(k for item in items for k in item)
    return {
        "entries": len(items),
        "keys": dict(keys),
        # Gender is a short code (an enumeration), so its values are kept.
        "gender": dict(Counter(_code(i.get("gender")) for i in items)),
        "ids_with_avocado_v2_prefix": sum(
            any(isinstance(v, str) and v.startswith("avocado_v2:") for v in i.values())
            for i in items
        ),
    }


async def run(out: dict[str, Any], pages: int) -> None:
    base.PROBE_ROUTES = {**base.PROBE_ROUTES, **ROUTES}
    store = SessionStore(profile_home())
    if not store.exists():
        raise base.Stop("no saved session")
    gateway = NoiseGateway(store.cookie_header, pacer=Pacer())
    connection = await gateway._open()  # one connection for every call
    probe = base.Probe(connection)
    try:
        async with connection:
            for name in ("voice_catalog_filters", "voice_available", "voice_catalog"):
                info, body = base.json_reply(await probe.send(name))
                info["counts"] = counts(entries(body))
                total = base.result_of(body).get("total")
                if isinstance(total, int):
                    info["total"] = total
                out[name] = info
            for page in range(1, pages):
                info, body = base.json_reply(
                    await probe.send("voice_catalog", {"page": str(page + 1)})
                )
                out[f"voice_catalog:page={page + 1}"] = {
                    "status": info["status"],
                    "counts": counts(entries(body)),
                }
    finally:
        out["noise_requests"] = probe.count


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pages", type=int, default=1, help="catalog pages to read")
    args = parser.parse_args()
    out: dict[str, Any] = {}
    code = 0
    try:
        asyncio.run(run(out, args.pages))
    except base.Stop as stop:
        out["stopped"] = str(stop)
        code = 2
    except MuseProblem as problem:
        out["stopped"] = problem.problem.type.rsplit("#", 1)[-1]
        code = 3
    args.out.write_text(json.dumps(out, indent=2, sort_keys=True), encoding="utf-8")
    print(f"{out.get('stopped', 'done')}: {out.get('noise_requests', 0)} requests")
    return code


if __name__ == "__main__":
    sys.exit(main())
