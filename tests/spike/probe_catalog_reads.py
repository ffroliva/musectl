"""Read-only shape probe for podcasts, chat search, the voice library and chat results.

Run by hand only, on the owner's own signed-in session; never in the test run or CI.
Spends no quota: GET calls only, through the guards of ``probe_wave_a_shapes``. The
output holds key names, value types, counts and protocol enumerations; no text or ids.

    uv run python tests/spike/probe_catalog_reads.py --out SHAPES.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import probe_wave_a_shapes as base

from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.mapping import Effect
from musectl.adapters.noise.pacer import Pacer
from musectl.adapters.noise.rpc import Route
from musectl.adapters.noise.wire import Header
from musectl.adapters.session_store import SessionStore
from musectl.configurator import profile_home
from musectl.domain.library import WorkspacePath
from musectl.domain.media import audio_format
from musectl.domain.problem import MuseProblem

ROUTES = {
    "chat_search": Route("GET", "/chat/search", Effect.READ),
    "voice_catalog": Route("GET", "/api/voice/catalog", Effect.READ),
    "voice_filters": Route("GET", "/api/voice/catalog/filters", Effect.READ),
    "custom_voices": Route("GET", "/api/voice/custom-voices", Effect.READ),
}
LIBRARY = {"source": "library", "limit": 5, "offset": 0}
CALLS: tuple[tuple[str, str, dict[str, object]], ...] = (
    ("chat_search:3", "chat_search", {"query": "image", "limit": 3}),
    ("chat_search:6", "chat_search", {"query": "image", "limit": 6}),
    ("chat_search:offset3", "chat_search", {"query": "image", "limit": 3, "offset": 3}),
    ("voices", "voice_catalog", LIBRARY),
    ("voices:gender_F", "voice_catalog", {**LIBRARY, "gender": "F"}),
    ("voices:gender_none", "voice_catalog", {**LIBRARY, "gender": "zqxj"}),
    ("history", "history", {"limit": 100}),
)
STATE_KEYS = ("event_name", "role", "status", "kind", "message_kind", "state")


def objects(value: object) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from objects(item)
    elif isinstance(value, list):
        for item in value:
            yield from objects(item)


def history_facts(body: Any) -> dict[str, Any]:
    """How results refer to their bytes, and what could say that Muse still answers."""
    states: Counter[str] = Counter()
    media: dict[str, Counter[str]] = {}
    for item in objects(body):
        for key in STATE_KEYS:
            if isinstance(item.get(key), str):
                states[f"{key}={base.enum(item[key])}"] += 1
        mime = item.get("mime") or item.get("mime_type") or item.get("mimeType")
        if isinstance(mime, str):
            major = base.enum(mime.split("/")[0])
            forms = media.setdefault(major, Counter())
            forms["keys=" + ",".join(sorted(item))] += 1
            base.reference_forms(item, forms)
    return {"states": dict(states), "media": {k: dict(v) for k, v in media.items()}}


def sizes(body: Any) -> dict[str, object]:
    """Counts that show whether a filter or a limit was obeyed; never a value."""
    inner = base.result_of(body) or (body if isinstance(body, dict) else {})
    found: dict[str, object] = {
        k: len(v) for k, v in inner.items() if isinstance(v, list)
    }
    if isinstance(inner.get("total"), int):
        found["total"] = inner["total"]
    if isinstance(inner.get("has_more"), bool):
        found["has_more"] = inner["has_more"]
    return found


def hit_ids(body: Any) -> list[str]:
    hits = body.get("hits", []) if isinstance(body, dict) else []
    return [str(h.get("chat_event", {}).get("message_id")) for h in hits]


async def audio_file(probe: base.Probe, body: Any) -> dict[str, Any]:
    """Whether the newest audio result can be read as a workspace file."""
    paths = [
        str(i["path"])
        for i in objects(body)
        if str(i.get("mime", "")).startswith("audio/") and not i.get("missing")
    ]
    if not paths:
        return {"found": 0}
    path = WorkspacePath.parse(paths[-1].split(":", 1)[-1].lstrip("/"))
    info, stat = base.json_reply(await probe.send("fs_stat", {"path": path.text}))
    size = base.result_of(stat).get("size")
    part = await probe.send(
        "fs_raw", suffix="/" + path.url_path(), headers=(Header("Range", "bytes=0-15"),)
    )
    return {
        "found": len(paths),
        "stat_status": info["status"],
        "has_size": isinstance(size, int) and size > 0,
        "raw_status": part.status,
        "raw_bytes": len(part.body),
        "format": audio_format(part.body),
    }


async def run(out: dict[str, Any]) -> None:
    base.PROBE_ROUTES = {**base.PROBE_ROUTES, **ROUTES}
    store = SessionStore(profile_home())
    if not store.exists():
        raise base.Stop("no saved session")
    gateway = NoiseGateway(store.cookie_header, pacer=Pacer())
    connection = await gateway._open()
    probe = base.Probe(connection)
    try:
        async with connection:
            ids: dict[str, list[str]] = {}
            for label, name, params in CALLS:
                info, body = base.json_reply(await probe.send(name, params or None))
                info["sizes"] = sizes(body)
                if name == "history":
                    info["facts"] = history_facts(body)
                    out["audio_file"] = await audio_file(probe, body)
                if name == "chat_search":
                    ids[label] = hit_ids(body)
                out[label] = info
            out["offset_moves_on"] = (
                ids["chat_search:offset3"] == ids["chat_search:6"][3:]
            )
    finally:
        out["noise_requests"] = probe.count


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out: dict[str, Any] = {}
    code = 0
    try:
        asyncio.run(run(out))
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
