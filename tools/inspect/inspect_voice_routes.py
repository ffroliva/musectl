"""Read-only probe for the routes the muse.ai page knows that concern voices.

    uv run python tools/inspect/inspect_voice_routes.py --out VOICE_ROUTES.json

Loads the signed-in page in headless Chromium, keeps the JavaScript it downloads in
memory, and writes only the quoted route paths in it that mention voices, speech or
TTS, with the number of scripts each appears in. It also counts the scripts that name
the ``avocado_v2:`` voice-id prefix. Spends no quota: it opens the home page and
sends nothing itself. Never types into the composer and never opens Settings.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from musectl.adapters.session_store import SessionStore
from musectl.configurator import profile_home

SETTLE_MS = 5000
ROUTE = re.compile(
    r"""["'`](/[\w\-/{}:.$]*?(?:voice|tts|speech|speaker)[\w\-/{}:.$]*)["'`]""",
    re.IGNORECASE,
)
VOICE_ID_PREFIX = "avocado_v2:"


def voice_routes(scripts: list[str]) -> dict[str, Any]:
    """The voice-related route paths across ``scripts``, each with its script count."""
    found: Counter[str] = Counter()
    for text in scripts:
        found.update(set(ROUTE.findall(text)))
    return {
        "scripts": len(scripts),
        "routes": dict(sorted(found.items())),
        "scripts_naming_voice_ids": sum(VOICE_ID_PREFIX in t for t in scripts),
    }


async def run(state: Path) -> dict[str, Any]:
    from playwright.async_api import async_playwright

    scripts: list[str] = []
    pending: list[asyncio.Task[None]] = []

    async def keep(response: Any) -> None:
        if response.request.resource_type == "script":
            try:
                scripts.append(await response.text())
            except Exception:  # noqa: BLE001 - a script that cannot be read is skipped
                return

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        context = await browser.new_context(storage_state=str(state))
        page = await context.new_page()
        page.on("response", lambda r: pending.append(asyncio.ensure_future(keep(r))))
        await page.goto("https://muse.ai/", wait_until="load", timeout=60000)
        await page.wait_for_timeout(SETTLE_MS)
        await asyncio.gather(*pending)
        await browser.close()
    return voice_routes(scripts)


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
    print(
        f"{found['scripts']} scripts, {len(found['routes'])} voice routes: wrote {args.out}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
