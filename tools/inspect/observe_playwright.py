"""One observed multi-voice TTS turn in headless Playwright. Spends Muse quota.

    uv run python tools/inspect/observe_playwright.py OUT.mp3

Prints how the chat history loads and what the page shows until the audio card
arrives, then captures the card. Reads .auth/muse_state.json, never writes it.
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import time
from pathlib import Path

from headless_tts_test import AUDIO_CARD, AUTH_STATE, CAPTURE_AUDIO_JS
from playwright.async_api import async_playwright

PROMPT = """Generate conversation:
--speaker Marcus=avocado_v2:vd2_r82_rep5k_0172_v068_28k_g5k
--speaker Elena=Calming Shawl
--speed 100
--format mp3
--text "Marcus: The lighthouse keeper left a note on the door.
Elena: What did it say?" """

PROBE = """(known) => {
  const rows = [...document.querySelectorAll('[data-message-id]')];
  const log = document.querySelector('[role="log"]');
  return {
    log: log ? [...log.attributes].filter(a => a.name.startsWith('data-'))
      .map(a => a.name + '=' + a.value).join(' ') : null,
    rows: rows.length,
    ids: rows.map(r => r.dataset.messageId),
    fresh: rows.filter(r => !known.includes(r.dataset.messageId)).map(r => ({
      id: r.dataset.messageId.slice(-6),
      role: r.dataset.messageRole,
      busy: [...r.querySelectorAll('[aria-busy]')].map(e => e.getAttribute('aria-busy')).join(),
      card: !!r.querySelector('[data-testid="hatch-chat-attachment-presentation-audio"]'),
      text: (r.innerText || '').slice(0, 80),
    })),
    stop: [...document.querySelectorAll('button[aria-label^="Stop"]')]
      .map(b => b.getAttribute('aria-label')),
  };
}"""


async def main(out: Path) -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context(storage_state=str(AUTH_STATE))
        page = await ctx.new_page()
        start = time.monotonic()

        def t() -> str:
            return f"t={time.monotonic() - start:.1f}s"

        await page.goto("https://muse.ai", wait_until="load", timeout=40000)
        await page.wait_for_selector('textarea[placeholder="Message"]', timeout=30000)
        print(t(), "composer visible")
        last = None
        for _ in range(40):
            s = await page.evaluate(PROBE, [])
            state = (s["log"], s["rows"])
            if state != last:
                print(t(), "history", state)
                last = state
            await page.wait_for_timeout(250)

        base = (await page.evaluate(PROBE, []))["ids"]
        box = page.locator('textarea[placeholder="Message"]')
        await box.fill(PROMPT)
        await box.press("Enter")
        start = time.monotonic()
        last = None
        while time.monotonic() - start < 180:
            await page.wait_for_timeout(500)
            s = await page.evaluate(PROBE, base)
            state = json.dumps({"fresh": s["fresh"], "stop": s["stop"]})
            if state != last:
                print(t(), state)
                last = state
            if not s["stop"] and any(r["card"] for r in s["fresh"]):
                break
        cards = await page.locator(AUDIO_CARD).count()
        data = await page.evaluate(CAPTURE_AUDIO_JS, [AUDIO_CARD, cards - 1])
        out.write_bytes(base64.b64decode(data))
        print(t(), "captured", out.stat().st_size, "bytes")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
