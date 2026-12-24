"""Read-only probe of the RPCs the muse.ai page sends over its encrypted WebSocket.

    uv run python tools/inspect/inspect_traffic.py --out FINDINGS.json

Loads the signed-in page in headless Chromium and visits read-only views. An init
script wraps ``crypto.subtle.encrypt``/``decrypt`` for AES-GCM so the Noise
transport plaintexts reach this process through a binding. They are held in
memory only and reduced to routes, key names and value types: no value, token,
text or id is written. If the page does not use WebCrypto, the output records
``no-webcrypto``. Never types into the composer and never opens Settings.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import re
import sys
from collections import defaultdict
from itertools import pairwise
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from musectl.adapters.noise import wire
from musectl.adapters.session_store import SessionStore
from musectl.configurator import profile_home

VIEWS = (
    ("/", ()),
    ("/library/artifacts", ("Spaces", "Documents")),
    ("/library/media", ("Images", "Videos")),
    ("/library/podcasts", ()),
    ("/library/files", ()),
)
SETTLE_MS = 5000

HOOK = """(() => {
  const subtle = crypto.subtle;
  const enc = subtle.encrypt.bind(subtle), dec = subtle.decrypt.bind(subtle);
  const b64 = (buf) => {
    const u = new Uint8Array(buf instanceof ArrayBuffer ? buf : buf.buffer.slice(
      buf.byteOffset, buf.byteOffset + buf.byteLength));
    let s = ''; for (let i = 0; i < u.length; i += 0x8000)
      s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
    return btoa(s);
  };
  const gcm = (a) => a && (a === 'AES-GCM' || a.name === 'AES-GCM');
  subtle.encrypt = async (alg, key, data) => {
    if (gcm(alg)) { try { window.__noiseProbe('tx', b64(data)); } catch (e) {} }
    return enc(alg, key, data);
  };
  subtle.decrypt = async (alg, key, data) => {
    const out = await dec(alg, key, data);
    if (gcm(alg)) { try { window.__noiseProbe('rx', b64(out)); } catch (e) {} }
    return out;
  };
})();"""

_PATTERNS = (
    ("uuid", re.compile(r"[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")),
    ("iso8601", re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")),
    ("url", re.compile(r"https?://")),
    ("digits", re.compile(r"\d+")),
    ("hex", re.compile(r"[0-9a-fA-F]{16,}")),
    ("id-grammar", re.compile(r"[A-Za-z0-9_.:-]{1,128}")),
)


def _str_class(value: str) -> str:
    for name, pattern in _PATTERNS:
        if pattern.fullmatch(value) or (name == "url" and pattern.match(value)):
            return f"str:{name}"
    return "str"


# Protocol enumerations (not user data): their string values are recorded.
ENUM_KEYS = frozenset(
    {
        "preset",
        "kind",
        "type",
        "event",
        "status",
        "role",
        "collection",
        "placement",
        "sort",
        "wake_trigger",
        "transcript_mode",
        "capabilities",
        "outcome",
        "platform",
        "source",
        "surface",
        "mime_type",
        "state",
        "phase",
    }
)
ENUMS: dict[str, set[str]] = defaultdict(set)
_ENUM_VALUE = re.compile(r"[A-Za-z0-9_./:-]{1,48}")


def _note_enum(key: str, value: Any) -> None:
    values = value if isinstance(value, list) else [value]
    for item in values:
        if (
            isinstance(item, str)
            and _ENUM_VALUE.fullmatch(item)
            and len(ENUMS[key]) < 40
        ):
            ENUMS[key].add(item)


def shape(value: Any, depth: int = 0) -> Any:
    """The key and type tree of a JSON value; never a value."""
    if depth > 8:
        return "…"
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ENUM_KEYS:
                _note_enum(str(key), item)
        return {str(k): shape(v, depth + 1) for k, v in sorted(value.items())}
    if isinstance(value, list):
        merged: dict[str, Any] = {}
        for item in value[:20]:
            merged[json.dumps(shape(item, depth + 1), sort_keys=True)] = shape(
                item, depth + 1
            )
        return {"[]": list(merged.values()), "len>0": bool(value)}
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float):
        return type(value).__name__
    if isinstance(value, str):
        return _str_class(value)
    return "null" if value is None else type(value).__name__


VALUE_HEADERS = frozenset({"accept-encoding", "content-encoding", "content-type"})
_ID_SEGMENT = re.compile(r"^[0-9a-fA-F-]{16,}$|^\d+$|.*[0-9].*[0-9].*[0-9].*")


def template(path: str) -> tuple[str, list[str]]:
    """``/a/<id>?k=v`` -> (``/a/{}``, [``k``]): segments that look like data are masked."""
    parts = urlsplit(path)
    if parts.path.startswith(
        ("/fs/raw/", "/fs/thumbnail/")
    ):  # the rest is a user file path
        return "/".join(parts.path.split("/")[:3]) + "/{path}", sorted(
            {k for k, _ in parse_qsl(parts.query, keep_blank_values=True)}
        )
    segments = ["{}" if _ID_SEGMENT.match(s) else s for s in parts.path.split("/")]
    keys = sorted({k for k, _ in parse_qsl(parts.query, keep_blank_values=True)})
    return "/".join(segments), keys


def seq_facts(events: list[Any]) -> dict[str, Any]:
    """Ordering facts of every integer field whose name contains ``seq``, in event order."""
    series: dict[str, list[int]] = defaultdict(list)

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                here = f"{path}.{key}" if path else str(key)
                if (
                    "seq" in str(key).lower()
                    and isinstance(item, int)
                    and not isinstance(item, bool)
                ):
                    series[here].append(item)
                else:
                    walk(item, here)

    for event in events:
        walk(event, "")
    return {
        path: {
            "count": len(values),
            "non_decreasing": all(a <= b for a, b in pairwise(values)),
            "strictly_increasing": all(a < b for a, b in pairwise(values)),
            "starts_above_zero": values[0] > 0,
            "max_step": max((b - a for a, b in pairwise(values)), default=0),
        }
        for path, values in series.items()
    }


def decode_body(body: bytes, encoding: str) -> bytes:
    """Undo a Content-Encoding; unknown encodings are returned unchanged."""
    import zlib

    encoding = encoding.lower().strip()
    if encoding in {"gzip", "x-gzip"}:
        return zlib.decompress(body, 16 + zlib.MAX_WBITS)
    if encoding == "deflate":
        return zlib.decompress(body)
    if encoding == "br":
        import brotli  # type: ignore[import-not-found]  # run with: uv run --with brotli

        return brotli.decompress(body)
    if encoding == "zstd":
        import zstandard  # type: ignore[import-not-found]  # run with: uv run --with zstandard

        return zstandard.ZstdDecompressor().decompressobj().decompress(body)
    return body


def body_shape(body: bytes) -> Any:
    if not body:
        return "empty"
    try:
        return {"json": shape(json.loads(body))}
    except ValueError:
        pass
    try:
        lines = [json.loads(line) for line in body.splitlines() if line.strip()]
        return {"ndjson": shape(lines), "seq": seq_facts(lines)}
    except ValueError:
        return {"binary": True}


class Decoder:
    """Reassembles chunks per direction and records route shapes, value-free."""

    def __init__(self) -> None:
        self.reassembly = {"tx": wire.Reassembler(), "rx": wire.Reassembler()}
        self.counts: dict[str, int] = defaultdict(int)
        self.routes: dict[str, dict[str, Any]] = {}
        self.stream_route: dict[int, str] = {}
        self.bodies: dict[int, bytearray] = defaultdict(bytearray)
        self.encoding: dict[int, str] = {}
        self.services: set[int] = set()
        self.stream_ids: list[int] = []

    def feed(self, direction: str, plaintext: bytes) -> None:
        self.counts[direction] += 1
        try:
            message = self.reassembly[direction].feed(plaintext)
        except (wire.WireError, ValueError):
            self.counts[f"{direction}-not-a-chunk"] += 1
            return
        if message is None:
            return
        try:
            if direction == "tx":
                service, frame = wire.decode_request_envelope(message)
                self.services.add(service)
            else:
                frame = wire.decode_response_envelope(message)
        except (wire.WireError, ValueError):
            self.counts[f"{direction}-not-an-envelope"] += 1
            return
        self._frame(frame)

    def _route(self, stream_id: int) -> dict[str, Any]:
        name = self.stream_route.get(stream_id, "(unsolicited)")
        return self.routes.setdefault(name, {"count": 0})

    def _frame(self, frame: wire.ServiceFrame) -> None:
        event = frame.event
        if isinstance(event, wire.AppRequest):
            if frame.stream_id in self.bodies:  # a new socket reuses stream ids
                self._close_open(frame.stream_id)
            path, query = template(event.path)
            name = f"{event.verb} {path}"
            self.stream_route[frame.stream_id] = name
            self.stream_ids.append(frame.stream_id)
            entry = self._route(frame.stream_id)
            entry["count"] += 1
            entry["query_keys"] = sorted(set(entry.get("query_keys", [])) | set(query))
            entry["request_headers"] = sorted({h.key.lower() for h in event.headers})
            for header in event.headers:
                if header.key.lower() in VALUE_HEADERS:
                    entry.setdefault("request_header_values", {})[
                        header.key.lower()
                    ] = header.value
            entry.setdefault("request_bodies", []).append(body_shape(event.body))
            return
        entry = self._route(frame.stream_id)
        if isinstance(event, wire.AppResponse):
            entry.setdefault("statuses", [])
            entry["statuses"] = sorted({*entry["statuses"], event.status})
            entry["response_headers"] = sorted({h.key.lower() for h in event.headers})
            for header in event.headers:
                if header.key.lower() in VALUE_HEADERS:
                    values = entry.setdefault("header_values", {}).setdefault(
                        header.key.lower(), []
                    )
                    if header.value not in values:
                        values.append(header.value)
                if header.key.lower() == "content-encoding":
                    self.encoding[frame.stream_id] = header.value
            self.bodies[frame.stream_id] += event.body
            if event.end_body:
                self._finish(frame.stream_id, entry)
        elif isinstance(event, wire.BodyChunk):
            self.bodies[frame.stream_id] += event.data
            entry["body_chunks"] = entry.get("body_chunks", 0) + 1
            if event.end:
                self._finish(frame.stream_id, entry)
        elif isinstance(event, wire.Reset):
            entry["resets"] = entry.get("resets", 0) + 1

    def _body(self, stream_id: int, raw: bytes) -> bytes:
        try:
            return decode_body(raw, self.encoding.get(stream_id, ""))
        except Exception as error:  # noqa: BLE001 - a probe records, never stops
            self.counts[f"undecoded-{type(error).__name__}"] += 1
            return raw

    def _finish(self, stream_id: int, entry: dict[str, Any]) -> None:
        body = self._body(stream_id, bytes(self.bodies.pop(stream_id, b"")))
        self.encoding.pop(stream_id, None)
        shapes = entry.setdefault("response_bodies", [])
        found = body_shape(body)
        if found not in shapes:
            shapes.append(found)

    def _close_open(self, stream_id: int) -> str:
        name = self.stream_route.get(stream_id, "(unsolicited)")
        shapes = self._route(stream_id).setdefault("open_body_shapes", [])
        found = body_shape(self._body(stream_id, bytes(self.bodies.pop(stream_id))))
        self.encoding.pop(stream_id, None)
        if found not in shapes:
            shapes.append(found)
        return name

    def open_streams(self) -> dict[str, int]:
        """Streams with body bytes but no end: subscriptions still open at exit."""
        left: dict[str, int] = defaultdict(int)
        for stream_id in list(self.bodies):
            left[self._close_open(stream_id)] += 1
        return dict(left)

    def report(self) -> dict[str, Any]:
        ids = self.stream_ids
        return {
            "plaintexts": dict(self.counts),
            "services_addressed": sorted(self.services),
            "stream_ids_strictly_increase": all(a < b for a, b in pairwise(ids)),
            "first_stream_id_is_one": bool(ids) and ids[0] == 1,
            "open_streams_at_exit": self.open_streams(),
            "routes": self.routes,
            "enumerations": {k: sorted(v) for k, v in sorted(ENUMS.items())},
        }


BOOTSTRAP_KEYS = ("gatewayUrl", "vmName", "authToken", "notaryToken", "viewerLocale")


def bootstrap_keys(html: str) -> dict[str, bool]:
    """Whether each bootstrap key appears in the page, plain or JSON-escaped."""
    return {k: f'"{k}"' in html or f'\\"{k}\\"' in html for k in BOOTSTRAP_KEYS}


async def _click_tab(page: Any, name: str) -> bool:
    for role in ("tab", "button", "link"):
        tab = page.get_by_role(role, name=name, exact=True)
        if await tab.count():
            break
    else:
        return False
    await tab.first.click()
    await page.wait_for_timeout(SETTLE_MS)
    return True


async def run(state: Path) -> dict[str, Any]:
    from playwright.async_api import async_playwright

    decoder = Decoder()
    sockets: list[dict[str, Any]] = []
    hatch: dict[str, Any] = {}
    visited: dict[str, Any] = {}

    def on_socket(ws: Any) -> None:
        parts = urlsplit(ws.url)
        keys = sorted({k for k, _ in parse_qsl(parts.query, keep_blank_values=True)})
        sockets.append({"host": parts.hostname, "path": parts.path, "query_keys": keys})

    def on_request(request: Any) -> None:
        parts = urlsplit(request.url)
        if parts.hostname not in {
            "muse.ai",
            "www.muse.ai",
        } or not parts.path.startswith("/api/"):
            return
        path, query = template(parts.path)
        entry = hatch.setdefault(f"{request.method} {path}", {"count": 0})
        entry["count"] += 1
        entry["query_keys"] = query
        try:
            payload = request.post_data_json
        except (ValueError, TypeError):
            payload = "unparsed"
        if payload is not None:
            entry["request_body"] = shape(payload) if payload != "unparsed" else payload

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(storage_state=str(state))
        await context.expose_binding(
            "__noiseProbe",
            lambda _source, direction, data: decoder.feed(
                direction, base64.b64decode(data)
            ),
        )
        await context.add_init_script(HOOK)
        page = await context.new_page()
        page.on("websocket", on_socket)
        page.on("request", on_request)
        for path, tabs in VIEWS:
            response = await page.goto(
                "https://muse.ai" + path, wait_until="networkidle", timeout=60000
            )
            await page.wait_for_timeout(SETTLE_MS)
            visited[path] = {"final_path": urlsplit(page.url).path, "tabs": {}}
            if path == "/" and response is not None:
                visited[path]["bootstrap_keys"] = bootstrap_keys(await response.text())
            for tab in tabs:
                visited[path]["tabs"][tab] = await _click_tab(page, tab)
        await browser.close()

    if not decoder.counts:
        return {
            "result": "no-webcrypto",
            "sockets": sockets,
            "muse_api": hatch,
            "visited": visited,
        }
    return {
        "result": "captured",
        "sockets": sockets,
        "muse_api": hatch,
        "visited": visited,
        "noise": decoder.report(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    store = SessionStore(profile_home())
    if not store.exists():
        print("no saved session: run `musectl auth login` first", file=sys.stderr)
        return 1
    found = asyncio.run(run(store.state_path))
    args.out.write_text(json.dumps(found, indent=2, sort_keys=True), encoding="utf-8")
    print(f"{found['result']}: wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
