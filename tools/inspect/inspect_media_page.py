"""Headless probe of attachments and result viewers. Sends nothing, spends no quota.

    uv run python tools/inspect/inspect_media_page.py FILE [FILE ...]

Attaches the files and reports the composer's buttons, then opens the newest image
and video results in the chat history and reports what the viewer holds. Reads
.auth/muse_state.json, never writes it.
"""

from __future__ import annotations

import asyncio
import base64
import sys

from headless_tts_test import AUTH_STATE
from playwright.async_api import Error, Page, async_playwright

CARD = '[data-testid="hatch-chat-attachment-presentation-{}"]'
FETCH = """async (el) => {
  const u = new Uint8Array(await (await fetch(el.currentSrc || el.src)).arrayBuffer());
  let s = '';
  for (let i = 0; i < u.length; i += 0x8000)
    s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
  return btoa(s);
}"""
DIALOG = """() => {
  const d = document.querySelector('[role="dialog"]');
  return {
    imgs: [...d.querySelectorAll('img')].map(i => i.naturalWidth),
    videos: [...d.querySelectorAll('video')].map(v => [v.videoWidth, v.readyState]),
  };
}"""


async def buttons(page: Page) -> list[str]:
    return await page.evaluate(
        "() => [...document.querySelectorAll('button[aria-label]')]"
        ".map(b => b.getAttribute('aria-label'))"
        ".filter(l => /attach|send|remove/i.test(l))"
    )


async def open_newest(page: Page, kind: str) -> None:
    card = page.locator(CARD.format(kind)).last
    await card.scroll_into_view_if_needed()
    if kind == "image":
        button = card.locator('button[aria-label^="Open generated image"]')
        await button.click(timeout=30000)
    else:
        await card.click(timeout=30000)
    await page.wait_for_timeout(6000)
    print(kind, "viewer", await page.evaluate(DIALOG))
    media = page.locator(
        '[role="dialog"] video' if kind == "video" else "[role=dialog] img"
    )
    sizes = await media.evaluate_all(
        "els => els.map(e => e.videoWidth || e.naturalWidth)"
    )
    largest = media.nth(max(range(len(sizes)), key=lambda i: sizes[i]))
    data = base64.b64decode(await largest.evaluate(FETCH))
    print(kind, "bytes", len(data))
    await page.click('[role="dialog"] button[aria-label="Close"]')
    await page.wait_for_timeout(800)


async def main(files: list[str]) -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context(storage_state=str(AUTH_STATE))
        page = await ctx.new_page()
        await page.goto("https://muse.ai", wait_until="load", timeout=40000)
        await page.wait_for_selector(
            '[role="log"][data-initial-history-motion="complete"]', timeout=30000
        )
        print(
            "h264:",
            await page.evaluate(
                "() => document.createElement('video')"
                ".canPlayType('video/mp4; codecs=\"avc1.64001f, mp4a.40.2\"')"
            ),
        )
        print("before attach", await buttons(page))
        await page.set_input_files('input[type="file"]', files)
        await page.wait_for_timeout(8000)
        print("after attach", await buttons(page))
        print("dialog after attach", await page.locator('[role="dialog"]').count())
        for kind in ("image", "video"):
            try:
                await open_newest(page, kind)
            except (Error, ValueError) as exc:  # report and go on to the next kind
                print(kind, "failed:", type(exc).__name__, str(exc)[:300])
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
