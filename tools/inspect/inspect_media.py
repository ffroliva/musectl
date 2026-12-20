"""Probe how media is found and produced over the Noise socket: shapes and counts only.

Run by hand only, with the owner's go-ahead. Phase ``browse`` pages the media library and
the main chat history (no quota). Phase ``generate`` sends ONE image prompt from the chat
composer (spends quota) and is skipped unless ``--generate`` is given; it is never retried.
Nothing identifying is written: no file names, paths, ids, prompts or URLs, only key
names, counts, kinds and enumerations.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

sys.path.insert(0, str(Path(__file__).parent))
from inspect_traffic import (
    HOOK,
    SETTLE_MS,
    Decoder,
    _click_tab,
    shape,
    template,
)

from musectl.adapters.session_store import SessionStore
from musectl.configurator import profile_home

COMPOSER = 'textarea[placeholder="Message"]'
PROMPT = "Generate an image: a single red apple on a plain white table"
SCROLLS = 12
GENERATE_WAIT_S = 240


def _expiry_hours(url: str, now: float) -> float | None:
    """Hours until a signed URL expires, when it names an expiry; never the URL itself."""
    query = dict(parse_qsl(urlsplit(url).query))
    for key in ("oe", "Expires", "expires", "X-Amz-Expires", "exp"):
        raw = query.get(key)
        if raw is None:
            continue
        try:
            stamp = int(raw, 16) if key == "oe" else int(raw)
        except ValueError:
            return None
        if key == "X-Amz-Expires":
            return round(stamp / 3600, 1)
        return round((stamp - now) / 3600, 1)
    return None


class MediaDecoder(Decoder):
    """Adds per-phase route lists and aggregate facts about media and chat resources."""

    def __init__(self) -> None:
        super().__init__()
        self.phase = "start"
        self.phase_routes: dict[str, Counter[str]] = defaultdict(Counter)
        self.library = {
            "responses": 0,
            "entries": 0,
            "kinds": Counter(),
            "with_source_chat": 0,
            "with_resource_id": 0,
            "variant_keys": Counter(),
            "url_hosts": Counter(),
            "url_query_keys": Counter(),
            "expiry_hours": [],
            "has_more": Counter(),
            "page_sizes": Counter(),
        }
        self.chat = {
            "events": 0,
            "with_resources": 0,
            "resource_shapes": [],
            "event_names_with_resources": Counter(),
            "event_names": Counter(),
            "resource_kinds": Counter(),
            "uri_forms": Counter(),
        }

    def _frame(self, frame: Any) -> None:
        from musectl.adapters.noise import wire

        if isinstance(frame.event, wire.AppRequest):
            path = frame.event.path.split("?", 1)[0]
            name = (
                f"{frame.event.verb} {path if '/fs/raw' not in path else '/fs/raw/…'}"
            )
            self.phase_routes[self.phase][name.split("/fs/thumbnail")[0]] += 1
        super()._frame(frame)

    def _finish(self, stream_id: int, entry: dict[str, Any]) -> None:
        name = self.stream_route.get(stream_id, "")
        raw = bytes(self.bodies.get(stream_id, b""))
        body = self._body(stream_id, raw)
        super()._finish(stream_id, entry)
        for doc in _json_docs(body):
            if "/fs/library" in name:
                self._library(doc)
            elif "/chat/" in name:
                self._chat(doc)

    def _close_open(self, stream_id: int) -> str:
        name = self.stream_route.get(stream_id, "")
        if "/chat/" in name:
            for doc in _json_docs(self._body(stream_id, bytes(self.bodies[stream_id]))):
                self._chat(doc)
        return super()._close_open(stream_id)

    def _library(self, doc: Any) -> None:
        result = doc.get("result", doc) if isinstance(doc, dict) else None
        if not isinstance(result, dict) or not isinstance(result.get("entries"), list):
            return
        lib = self.library
        lib["responses"] += 1
        lib["has_more"][str(result.get("has_more"))] += 1
        lib["page_sizes"][len(result["entries"])] += 1
        now = time.time()
        stamps = [
            (i.get("modified_ms"), i)
            for i in result["entries"]
            if isinstance(i, dict) and isinstance(i.get("modified_ms"), int)
        ]
        if stamps:
            ms, newest = max(stamps, key=lambda pair: pair[0])
            media = newest.get("media") if isinstance(newest.get("media"), dict) else {}
            lib.setdefault("newest_by_phase", {})[self.phase] = {
                "age_s": round(now - ms / 1000),
                "kind": str(media.get("kind", "(none)")),
                "source_chat": isinstance(newest.get("source_chat"), dict),
            }
        for item in result["entries"]:
            if not isinstance(item, dict):
                continue
            lib["entries"] += 1
            media = item.get("media") if isinstance(item.get("media"), dict) else {}
            lib["kinds"][str(media.get("kind", "(none)"))] += 1
            lib["with_source_chat"] += isinstance(item.get("source_chat"), dict)
            lib["with_resource_id"] += bool(media.get("resource_id"))
            variants = (
                media.get("variants") if isinstance(media.get("variants"), dict) else {}
            )
            for key, url in variants.items():
                lib["variant_keys"][key] += 1
                if isinstance(url, str) and url.startswith("http"):
                    parts = urlsplit(url)
                    host = parts.hostname or ""
                    lib["url_hosts"][".".join(host.split(".")[-2:])] += 1
                    for k, _ in parse_qsl(parts.query):
                        lib["url_query_keys"][k] += 1
                    hours = _expiry_hours(url, now)
                    if hours is not None:
                        lib["expiry_hours"].append(hours)

    def _chat(self, doc: Any) -> None:
        events: list[Any] = []
        if isinstance(doc, dict):
            result = doc.get("result")
            if isinstance(result, dict) and isinstance(result.get("chat_events"), list):
                events = result["chat_events"]
            elif "event_name" in doc or "resources" in doc:
                events = [doc]
            elif isinstance(doc.get("payload"), dict):
                events = [doc["payload"]]
        for event in events:
            if not isinstance(event, dict):
                continue
            self.chat["events"] += 1
            stamp = event.get("occurred_at_ms")
            newest = self.chat.setdefault("newest", {})
            if isinstance(stamp, int) and stamp > newest.get("_ms", 0):
                found = event.get("resources") or []
                newest.update(
                    _ms=stamp,
                    age_s=round(time.time() - stamp / 1000),
                    role=str(event.get("role"))[:16],
                    event_name=str(event.get("event_name"))[:32],
                    text_ready=event.get("display_text_ready"),
                    presentation_shape=shape((event.get("presentations") or [None])[0])
                    if isinstance(event.get("presentations"), list)
                    else shape((event.get("payload") or {}).get("presentations")),
                    payload_keys=sorted((event.get("payload") or {}).keys())[:40],
                    resource_kinds=sorted(
                        {str(r.get("kind")) for r in found if isinstance(r, dict)}
                    ),
                )
            name = str(event.get("event_name") or event.get("type") or "(none)")[:48]
            self.chat["event_names"][name] += 1
            resources = event.get("resources")
            if isinstance(resources, list) and resources:
                self.chat["with_resources"] += 1
                self.chat["event_names_with_resources"][name] += 1
                for resource in resources:
                    if isinstance(resource, dict):
                        self.chat["resource_kinds"][str(resource.get("kind"))[:24]] += 1
                        self.chat["uri_forms"][_uri_form(resource.get("uri"))] += 1
                found = shape(resources[0])
                if found not in self.chat["resource_shapes"]:
                    self.chat["resource_shapes"].append(found)

    def facts(self) -> dict[str, Any]:
        lib = dict(self.library)
        hours = sorted(lib.pop("expiry_hours"))
        lib["expiry_hours_min_max"] = [hours[0], hours[-1]] if hours else None
        return {
            "phase_routes": {k: dict(v) for k, v in self.phase_routes.items()},
            "library": {
                k: dict(v) if isinstance(v, Counter) else v for k, v in lib.items()
            },
            "chat": {
                k: dict(v) if isinstance(v, Counter) else v
                for k, v in self.chat.items()
            },
        }


def _uri_form(uri: object) -> str:
    """The scheme and first path segment only, e.g. ``https://*.metaaivm.com/fs``."""
    if not isinstance(uri, str):
        return type(uri).__name__
    parts = urlsplit(uri)
    if parts.scheme in {"http", "https"}:
        tail = ".".join((parts.hostname or "").split(".")[-2:])
        first = parts.path.strip("/").split("/", 1)[0]
        return f"{parts.scheme}://*.{tail}/{first}" + ("?q" if parts.query else "")
    head = uri.split("/", 1)[0]
    return f"{parts.scheme}:" if parts.scheme else f"{head}/…"


def _json_docs(body: bytes) -> list[Any]:
    text = body.decode("utf-8", "replace").strip()
    if not text:
        return []
    try:
        return [json.loads(text)]
    except ValueError:
        pass
    docs = []
    for line in text.splitlines():
        try:
            docs.append(json.loads(line))
        except ValueError:
            continue
    return docs


async def _scroll(page: Any, times: int) -> None:
    for _ in range(times):
        await page.mouse.wheel(0, 4000)
        await page.wait_for_timeout(1500)


async def _open_first_item(page: Any) -> dict[str, Any]:
    """Open the first media tile; record where it leads (path template) and chat links."""
    try:
        await page.goto("https://muse.ai/library/media", wait_until="domcontentloaded")
        await page.wait_for_timeout(SETTLE_MS)
        await _click_tab(page, "Images")
        before = template(urlsplit(page.url).path)[0]
        tile = page.locator("main img").first
        await tile.click(timeout=15000)
        await page.wait_for_timeout(SETTLE_MS)
        controls = []
        for role in ("link", "button"):
            for name in await page.get_by_role(role).all_inner_texts():
                label = " ".join(name.split())[:40]
                if "chat" in label.lower() and label not in controls:
                    controls.append(label)
        return {
            "path_before": before,
            "path_after": template(urlsplit(page.url).path)[0],
            "chat_controls": controls,
        }
    except Exception as error:  # noqa: BLE001 - a probe records, never stops
        return {"error": type(error).__name__}


async def run(state: Path, generate: bool) -> dict[str, Any]:
    from playwright.async_api import async_playwright

    decoder = MediaDecoder()
    notes: dict[str, Any] = {}
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(storage_state=str(state))
        await context.expose_binding(
            "__noiseProbe",
            lambda _s, direction, data: decoder.feed(direction, base64.b64decode(data)),
        )
        await context.add_init_script(HOOK)
        page = await context.new_page()
        await page.set_viewport_size({"width": 1400, "height": 1000})

        decoder.phase = "library"
        await page.goto(
            "https://muse.ai/library/media",
            wait_until="domcontentloaded",
            timeout=60000,
        )
        await page.wait_for_timeout(SETTLE_MS)
        for tab in ("Images", "Videos"):
            notes[f"tab_{tab}"] = await _click_tab(page, tab)
            await page.mouse.move(700, 600)
            await _scroll(page, SCROLLS)

        decoder.phase = "library-open-item"
        notes["open_item"] = await _open_first_item(page)

        decoder.phase = "chat-history"
        await page.goto(
            "https://muse.ai/", wait_until="domcontentloaded", timeout=60000
        )
        await page.wait_for_timeout(SETTLE_MS)
        await page.mouse.move(700, 400)
        for _ in range(SCROLLS):
            await page.mouse.wheel(0, -6000)
            await page.wait_for_timeout(1500)

        if generate:
            decoder.phase = "generate"
            await page.wait_for_selector(COMPOSER, timeout=30000)
            await page.fill(COMPOSER, PROMPT)
            # One Enter, never repeated: from here the prompt may be sent.
            await page.press(COMPOSER, "Enter")
            notes["generate_sent"] = True
            before = decoder.chat["with_resources"]
            deadline = time.monotonic() + GENERATE_WAIT_S
            while time.monotonic() < deadline:
                await page.wait_for_timeout(5000)
                if decoder.chat["with_resources"] > before:
                    notes["resource_event_after_s"] = round(
                        GENERATE_WAIT_S - (deadline - time.monotonic())
                    )
                    break
            await page.wait_for_timeout(SETTLE_MS)
            decoder.phase = "after-generate-library"
            await page.goto(
                "https://muse.ai/library/media",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            await page.wait_for_timeout(SETTLE_MS)
        await browser.close()
    return {"notes": notes, "facts": decoder.facts(), "noise": decoder.report()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--generate", action="store_true", help="send ONE image prompt")
    args = parser.parse_args()
    store = SessionStore(profile_home())
    if not store.exists():
        print("no saved session: run `musectl auth login` first", file=sys.stderr)
        return 1
    found = asyncio.run(run(store.state_path, args.generate))
    args.out.write_text(
        json.dumps(found, indent=2, sort_keys=True, default=str), "utf-8"
    )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
