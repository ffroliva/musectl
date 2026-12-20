"""Read-only shape probe for library, workspace file, chat media and Feed replies.

Run by hand only, on the owner's own signed-in session; never in the test run or CI.
Spends no quota: every call goes through a route whose effect is READ, and the probe
refuses any other. One bootstrap and one connection serve every call, at most
``MAX_REQUESTS`` calls, at least ``GAP_S`` seconds apart; a 401, 403, 429 or 503 stops it.

The output holds shapes only: key names, value types, list lengths, statuses, header
names, protocol enumerations and URL host forms. Ids, titles, text, paths, URLs and
bytes stay in memory and are discarded.

    uv run python tests/spike/probe_wave_a_shapes.py --out SHAPES.json [--hosts]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.mapping import Effect
from musectl.adapters.noise.pacer import Pacer
from musectl.adapters.noise.rpc import ROUTES, Route, RpcResult, call
from musectl.adapters.noise.wire import Header
from musectl.adapters.noise.wire_trace import shape
from musectl.adapters.session_store import SessionStore
from musectl.configurator import profile_home
from musectl.domain.library import WorkspacePath
from musectl.domain.problem import MuseProblem

MAX_REQUESTS = 30
GAP_S = 1.2
STOP_STATUSES = frozenset({401, 403, 429, 503})
DEEP = -8  # wire_trace.shape stops at depth 8; starting lower reaches the Feed units.
# GET routes the web page sends by itself while it shows read-only views. Probe-local:
# they are not added to ROUTES in the package.
PROBE_ROUTES: Mapping[str, Route] = {
    "spaces": Route("GET", "/spaces/v2", Effect.READ),
    "podcast_feeds": Route("GET", "/api/podcasts/feeds", Effect.READ),
    "podcast_feed": Route("GET", "/api/podcasts/feed", Effect.READ),
    "podcast_episodes": Route("GET", "/api/podcasts/episodes", Effect.READ),
    "feed": Route("GET", "/api/feed", Effect.READ),
}
PRESET_CANDIDATES = (
    "media",
    "artifacts",
    "documents",
    "files",
    "podcasts",
    "spaces",
    "images",
    "videos",
    "audio",
    "all",
    "recent",
)
KNOWN_SEGMENTS = frozenset({"workspace", "user", "imagine_media", "media_library"})
_WORD = re.compile(r"[a-z]{1,12}", re.ASCII)
_ENUM = re.compile(r"[a-z][a-z0-9_.-]{0,39}", re.ASCII)
_EXT = re.compile(r"[a-z0-9]{1,8}", re.ASCII)
_URI_KEYS = frozenset(
    {
        "uri",
        "url",
        "path",
        "image_path",
        "media_handle",
        "handle",
        "original",
        "hero_image_url",
        "image_urls",
        "icon_url",
    }
)


class Stop(Exception):
    """The probe stops; the reason carries no server value."""


def host_form(host: str | None) -> str:
    """The host with id-like labels masked; the registrable domain is kept."""
    if not host:
        return "<none>"
    labels = host.lower().split(".")
    head = [label if _WORD.fullmatch(label) else "<id>" for label in labels[:-2]]
    return ".".join([*head, *labels[-2:]])


def path_form(path: str) -> dict[str, Any]:
    segments = [s for s in path.strip("/").split("/") if s]
    ext = (
        segments[-1].rsplit(".", 1)[-1].lower()
        if segments and "." in segments[-1]
        else ""
    )
    return {
        "segments": len(segments),
        "prefix": [s if s in KNOWN_SEGMENTS else "<seg>" for s in segments[:2]],
        "ext": ext if _EXT.fullmatch(ext) else "<none>",
    }


def string_form(text: str) -> dict[str, Any]:
    """The form of a reference string: scheme, host form, query keys, path form."""
    parts = urlsplit(text)
    if parts.scheme in {"http", "https"}:
        return {
            "scheme": parts.scheme,
            "host": host_form(parts.hostname),
            "query_keys": sorted(
                {p.split("=", 1)[0] for p in parts.query.split("&") if p}
            ),
            "path": path_form(parts.path),
        }
    if parts.scheme and len(parts.scheme) < 16 and "/" not in parts.scheme:
        return {"scheme": parts.scheme, "path": path_form(text.split(":", 1)[1])}
    return {"scheme": "<none>", "path": path_form(text)}


def reference_forms(value: object, found: Counter[str], key: str = "") -> None:
    """Count the forms of every reference-like string under ``value``."""
    if isinstance(value, Mapping):
        for k, v in value.items():
            reference_forms(v, found, str(k))
    elif isinstance(value, list):
        for item in value:
            reference_forms(item, found, key)
    elif isinstance(value, str) and key in _URI_KEYS and value:
        found[json.dumps({"key": key, **string_form(value)}, sort_keys=True)] += 1


def enum(value: object) -> str:
    return value if isinstance(value, str) and _ENUM.fullmatch(value) else "<other>"


class Probe:
    def __init__(self, connection: Any) -> None:
        self._connection = connection
        self._last = 0.0
        self.count = 0

    async def send(
        self,
        name: str,
        params: Mapping[str, object] | None = None,
        *,
        suffix: str = "",
        headers: tuple[Header, ...] = (),
        max_bytes: int = 8 * 1024 * 1024,
    ) -> RpcResult:
        route = ROUTES.get(name) or PROBE_ROUTES[name]
        if route.effect is not Effect.READ or route.stream:
            raise Stop(f"{name} is not a plain READ route")
        if name in PROBE_ROUTES and route.verb != "GET":
            raise Stop(f"{name} probe route must be a GET")
        if self.count >= MAX_REQUESTS:
            raise Stop("request budget used up")
        await asyncio.sleep(max(0.0, self._last + GAP_S - time.monotonic()))
        self.count += 1
        try:
            return await call(
                self._connection,
                route,
                params,
                suffix=suffix,
                headers=(Header("Accept-Encoding", "identity"), *headers),
                max_bytes=max_bytes,
            )
        finally:
            self._last = time.monotonic()


def head(result: RpcResult) -> dict[str, Any]:
    named = {h.key.lower(): h.value for h in result.headers}
    if result.status in STOP_STATUSES:
        raise Stop(f"status {result.status}")
    if named.get("content-encoding", "identity").lower() != "identity":
        raise Stop("encoded reply")
    return {
        "status": result.status,
        "header_names": sorted(named),
        "content_type": named.get("content-type", "<none>"),
        "body_bytes": len(result.body),
    }


def json_reply(result: RpcResult) -> tuple[dict[str, Any], Any]:
    info = head(result)
    try:
        body = json.loads(result.body)
    except ValueError:
        info["body"] = "not JSON"
        return info, None
    info["body"] = shape(body, DEEP)
    return info, body


def result_of(body: Any) -> dict[str, Any]:
    if isinstance(body, dict) and isinstance(body.get("result"), dict):
        return body["result"]
    return {}


async def library(probe: Probe, out: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for label, params in (
        ("media_limit20", {"limit": 20, "offset": 0, "preset": "media"}),
        ("media_limit100", {"limit": 100, "offset": 0, "preset": "media"}),
        ("artifacts_limit20", {"limit": 20, "offset": 0, "preset": "artifacts"}),
    ):
        info, body = json_reply(await probe.send("fs_library", params))
        rows = [e for e in result_of(body).get("entries", []) if isinstance(e, dict)]
        info["entries"] = len(rows)
        info["media_kinds"] = dict(
            Counter(enum((e.get("media") or {}).get("kind")) for e in rows)
        )
        info["mime_majors"] = dict(
            Counter(
                enum(str((e.get("media") or {}).get("mime_type", "")).split("/")[0])
                for e in rows
            )
        )
        info["name_exts"] = dict(
            Counter(path_form(str(e.get("name", "")))["ext"] for e in rows)
        )
        info["path_forms"] = dict(
            Counter(
                json.dumps(path_form(str(e.get("path", ""))), sort_keys=True)
                for e in rows
            )
        )
        info["with_source_chat"] = sum(1 for e in rows if e.get("source_chat"))
        forms: Counter[str] = Counter()
        reference_forms([e.get("media") for e in rows], forms)
        info["media_reference_forms"] = dict(forms)
        out[f"fs_library:{label}"] = info
        entries.extend(rows)
    await unknown_preset(probe, out)
    return entries


async def unknown_preset(probe: Probe, out: dict[str, Any]) -> None:
    params = {"limit": 1, "offset": 0, "preset": "probe-unknown"}
    info, body = json_reply(await probe.send("fs_library", params))
    error = body.get("error") if isinstance(body, dict) else None
    message = str(error.get("message", "")) if isinstance(error, dict) else ""
    info["error_code"] = (
        enum(error.get("code")) if isinstance(error, dict) else "<none>"
    )
    named = [c for c in PRESET_CANDIDATES if re.search(rf"\b{c}\b", message)]
    info["message_names_candidates"] = named
    out["fs_library:unknown_preset"] = info
    for preset in named:
        if preset in {"media", "artifacts"}:
            continue
        reply, page = json_reply(
            await probe.send("fs_library", {"limit": 20, "offset": 0, "preset": preset})
        )
        rows = result_of(page).get("entries", [])
        reply["entries"] = len(rows) if isinstance(rows, list) else "<not list>"
        out[f"fs_library:preset_{preset}"] = reply


async def files(
    probe: Probe, out: dict[str, Any], entries: list[dict[str, Any]]
) -> None:
    for label, path in (("root_empty", ""), ("root_workspace", "workspace")):
        info, body = json_reply(await probe.send("fs_list", {"path": path}))
        rows = body.get("entries", []) if isinstance(body, dict) else []
        rows = rows or result_of(body).get("entries", [])
        info["entries"] = len(rows)
        info["types"] = dict(
            Counter(enum(r.get("type")) for r in rows if isinstance(r, dict))
        )
        out[f"fs_list:{label}"] = info
    small = sorted(
        (
            e
            for e in entries
            if (e.get("media") or {}).get("kind") == "image"
            and isinstance(e.get("size"), int)
            and 0 < e["size"] <= 4 * 1024 * 1024
            and isinstance(e.get("path"), str)
        ),
        key=lambda e: e["size"],
    )
    if not small:
        out["fs_raw"] = "no image entry of 4 MiB or less"
        return
    target = small[0]
    path = WorkspacePath.parse(target["path"])
    info, body = json_reply(await probe.send("fs_stat", {"path": path.text}))
    info["size_matches_library"] = result_of(body).get("size") == target["size"]
    out["fs_stat"] = info
    ranged = await probe.send(
        "fs_raw", suffix="/" + path.url_path(), headers=(Header("Range", "bytes=0-15"),)
    )
    named = {h.key.lower() for h in ranged.headers}
    out["fs_raw:range_0_15"] = {
        **head(ranged),
        "has_content_range": "content-range" in named,
        "body_is_16_bytes": len(ranged.body) == 16,
        "body_is_whole_file": len(ranged.body) == target["size"],
    }
    whole = await probe.send(
        "fs_raw", suffix="/" + path.url_path(), max_bytes=target["size"] + 65536
    )
    out["fs_raw:whole"] = {
        **head(whole),
        "body_is_whole_file": len(whole.body) == target["size"],
    }


async def chat_media(
    probe: Probe, out: dict[str, Any], entries: list[dict[str, Any]]
) -> None:
    chats: dict[str, str] = {}
    for e in entries:
        kind = (e.get("media") or {}).get("kind")
        session = (e.get("source_chat") or {}).get("session_id")
        if isinstance(kind, str) and isinstance(session, str) and kind not in chats:
            chats[kind] = session
    for kind, session in chats.items():
        query = {
            "limit": "100",
            "max_bytes": "4000000",
            "transcript_mode": "messages",
            "session_id": session,
        }
        info, body = json_reply(await probe.send("history", query))
        events = result_of(body).get("chat_events", [])
        events = [e for e in events if isinstance(e, dict)]
        with_resources = [e for e in events if e.get("resources")]
        forms: Counter[str] = Counter()
        reference_forms(events, forms)
        info["events"] = len(events)
        info["events_with_resources"] = len(with_resources)
        info["resource_kinds"] = dict(
            Counter(
                enum(r.get("kind"))
                for e in with_resources
                for r in e["resources"]
                if isinstance(r, dict)
            )
        )
        info["event_names"] = dict(Counter(enum(e.get("event_name")) for e in events))
        info["reference_forms"] = dict(forms)
        info["resources_shape"] = shape(
            [r for e in with_resources for r in e["resources"]], DEEP
        )
        info["presentation_payload_shape"] = shape(
            [
                e.get("payload")
                for e in events
                if isinstance(e.get("payload"), dict) and "image_path" in e["payload"]
            ],
            DEEP,
        )
        out[f"history:chat_with_{enum(kind)}"] = info


async def other_reads(probe: Probe, out: dict[str, Any]) -> None:
    info, _ = json_reply(await probe.send("spaces", {"include_constructing": "true"}))
    out["spaces_v2"] = info
    for name in ("podcast_feeds", "podcast_feed", "podcast_episodes"):
        out[name], _ = json_reply(await probe.send(name))
    info, body = json_reply(await probe.send("feed", {"timezone": "UTC"}))
    days = result_of(body).get("days", [])
    units = [
        u
        for d in days
        if isinstance(d, dict)
        for ed in d.get("editions", [])
        if isinstance(ed, dict)
        for u in ed.get("units", [])
        if isinstance(u, dict)
    ]
    info["days"] = len(days)
    info["units"] = len(units)
    info["unit_ids_unique"] = len({u.get("unit_id") for u in units}) == len(units)
    info["attachment_kinds"] = dict(
        Counter(enum((u.get("attachment") or {}).get("kind")) for u in units)
    )
    forms: Counter[str] = Counter()
    reference_forms(units, forms)
    info["reference_forms"] = dict(forms)
    out["feed"] = info


async def hosts(probe: Probe, out: dict[str, Any]) -> None:
    """Three calls that give the URL forms of library, chat and Feed media."""
    params = {"limit": 20, "offset": 0, "preset": "media"}
    _, body = json_reply(await probe.send("fs_library", params))
    rows = [e for e in result_of(body).get("entries", []) if isinstance(e, dict)]
    forms: Counter[str] = Counter()
    reference_forms(rows, forms)
    out["hosts:fs_library"] = dict(forms)
    session = next(
        (
            e["source_chat"]["session_id"]
            for e in rows
            if isinstance(e.get("source_chat"), dict)
            and isinstance(e["source_chat"].get("session_id"), str)
        ),
        None,
    )
    if session is not None:
        query = {
            "limit": "100",
            "max_bytes": "4000000",
            "transcript_mode": "messages",
            "session_id": session,
        }
        _, body = json_reply(await probe.send("history", query))
        forms = Counter()
        reference_forms(result_of(body).get("chat_events", []), forms)
        out["hosts:history"] = dict(forms)
    _, body = json_reply(await probe.send("feed", {"timezone": "UTC"}))
    forms = Counter()
    reference_forms(result_of(body).get("days", []), forms)
    out["hosts:feed"] = dict(forms)


async def run(out: dict[str, Any], only_hosts: bool = False) -> None:
    store = SessionStore(profile_home())
    if not store.exists():
        raise Stop("no saved session")
    gateway = NoiseGateway(store.cookie_header, pacer=Pacer())
    connection = await gateway._open()  # one connection for every call
    probe = Probe(connection)
    try:
        async with connection:
            if only_hosts:
                await hosts(probe, out)
                return
            entries = await library(probe, out)
            await files(probe, out, entries)
            await chat_media(probe, out, entries)
            await other_reads(probe, out)
    finally:
        out["noise_requests"] = probe.count


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hosts", action="store_true", help="only the URL forms")
    args = parser.parse_args()
    out: dict[str, Any] = {}
    code = 0
    try:
        asyncio.run(run(out, args.hosts))
    except Stop as stop:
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
