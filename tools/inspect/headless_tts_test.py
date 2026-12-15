"""
Headless Muse TTS spike — run with:
  uv run python tools/inspect/headless_tts_test.py

First run: opens a visible browser for manual login, saves auth state.
Subsequent runs: headless, reuses saved auth.

Tests:
  1. Single voice generation
  2. Multi-speaker dialogue (--speaker format)
  3. Emotion via --turn-description
  4. Download via --output + download link
"""

import asyncio
import base64
import json
import sys
from pathlib import Path

from playwright.async_api import TimeoutError as PlaywrightTimeout

# Auth state saved here after first login
AUTH_DIR = Path(__file__).parent.parent.parent / ".auth"
AUTH_STATE = AUTH_DIR / "muse_state.json"
OUTPUT_DIR = Path(__file__).parent.parent.parent / "output" / "spike"


async def ensure_auth(playwright):
    """Return a browser context with Muse auth. First run requires manual login."""
    AUTH_DIR.mkdir(parents=True, exist_ok=True)

    if AUTH_STATE.exists():
        browser = await playwright.chromium.launch(headless=True)
        ctx = await browser.new_context(storage_state=str(AUTH_STATE))
        page = await ctx.new_page()
        await page.goto("https://muse.ai", wait_until="load", timeout=30000)
        await page.wait_for_timeout(3000)

        logged_in = await page.evaluate("""() => {
            return document.querySelector('[role="log"]') !== null
                || document.querySelector('textarea[placeholder="Message"]') !== null;
        }""")
        if logged_in:
            print("[auth] Reused saved auth state — logged in")
            return ctx, page
        else:
            print("[auth] Saved state expired, need fresh login")
            await ctx.close()
            await browser.close()

    # First run or expired: persistent context for manual login (keeps profile)
    print("[auth] Opening visible browser — please log in to muse.ai")
    ctx = await playwright.chromium.launch_persistent_context(
        str(AUTH_DIR / "profile"),
        headless=False,
        slow_mo=100,
    )
    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
    await page.goto("https://muse.ai", wait_until="load", timeout=30000)

    print("[auth] Waiting for login (chat message area to appear)...")
    try:
        await page.wait_for_selector('textarea[placeholder="Message"]', timeout=300000)
    except PlaywrightTimeout:
        print("[auth] Timeout waiting for login")
        await ctx.close()
        sys.exit(1)

    # Save auth state from the persistent context
    state = await ctx.storage_state()
    AUTH_STATE.write_text(json.dumps(state, indent=2))
    print(f"[auth] Saved auth state to {AUTH_STATE}")

    # Close visible, reopen headless with saved state
    await ctx.close()
    browser = await playwright.chromium.launch(headless=True)
    ctx = await browser.new_context(storage_state=str(AUTH_STATE))
    page = await ctx.new_page()
    await page.goto("https://muse.ai", wait_until="load", timeout=30000)
    await page.wait_for_timeout(3000)
    print("[auth] Reopened headless — ready")
    return ctx, page


async def send_message(page, text, wait_secs=30):
    """Send a chat message and wait for the response."""
    textarea = page.locator('textarea[placeholder="Message"]')
    await textarea.fill(text)
    await page.wait_for_timeout(300)
    await textarea.press("Enter")
    await page.wait_for_timeout(wait_secs * 1000)


async def get_last_response(page):
    """Extract the last assistant message text."""
    return await page.evaluate("""() => {
        const log = document.querySelector('[role="log"]');
        if (!log) return '';
        return log.innerText.slice(-2000);
    }""")


# Play-capture, adapted from dtthaison/muse-mcp internal/musepage/page.go (MIT):
# an audio card has no <audio> until Play is pressed; pressing it loads a blob:
# URL into the page-wide player, which we pause and read from inside the page.
# No upload approval, no public link.
AUDIO_CARD = '[data-testid="hatch-chat-attachment-presentation-audio"]'

CAPTURE_AUDIO_JS = """async ([cardSel, n]) => {
  const card = document.querySelectorAll(cardSel)[n];
  const play = card && card.querySelector('button[aria-label="Play"]');
  if (!play) return '';
  const srcOf = a => a.currentSrc || a.src || '';
  const before = new Set([...document.querySelectorAll('audio')].map(srcOf));
  play.click();
  let src = '';
  for (let t = 0; t < 100 && !src; t++) {
    await new Promise(r => setTimeout(r, 100));
    const a = [...document.querySelectorAll('audio')].find(
      a => srcOf(a).startsWith('blob:') && (!before.has(srcOf(a)) || !a.paused));
    if (a) { a.pause(); src = srcOf(a); }
  }
  if (!src) return '';
  const u = new Uint8Array(await (await (await fetch(src)).blob()).arrayBuffer());
  let s = '';
  for (let i = 0; i < u.length; i += 0x8000)
    s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
  return btoa(s);
}"""


async def count_audio_cards(page) -> int:
    return await page.locator(AUDIO_CARD).count()


async def capture_audio(page, cards_before: int, save_path: Path) -> Path | None:
    """Save the newest audio card's bytes, if a new card appeared."""
    cards_now = await count_audio_cards(page)
    if cards_now <= cards_before:
        print(f"  [capture] no new audio card ({cards_before} -> {cards_now})")
        return None
    b64 = await page.evaluate(CAPTURE_AUDIO_JS, [AUDIO_CARD, cards_now - 1])
    if not b64:
        print("  [capture] Play did not load an audio blob")
        return None
    save_path.parent.mkdir(parents=True, exist_ok=True)
    save_path.write_bytes(base64.b64decode(b64))
    print(f"  [capture] saved {save_path.name} ({save_path.stat().st_size} bytes)")
    return save_path


async def run_tts(page, name: str, message: str, wait_secs: int) -> bool:
    before = await count_audio_cards(page)
    await send_message(page, message, wait_secs=wait_secs)
    print(f"  Response: {(await get_last_response(page))[-200:]}")
    saved = await capture_audio(page, before, OUTPUT_DIR / f"{name}.mp3")
    return saved is not None and _is_audio(saved.read_bytes())


def _is_audio(data: bytes) -> bool:
    # MP3 (ID3 tag or MPEG frame sync), WAV, OGG.
    return (
        data[:3] == b"ID3"
        or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)
        or data[:4] in (b"RIFF", b"OggS")
    )


async def open_voice_chat(page):
    """Use the main chat — side chats may not be visible in headless."""
    # Just verify the message textarea is present
    try:
        await page.wait_for_selector('textarea[placeholder="Message"]', timeout=15000)
        print("[nav] Chat ready (main chat)")
    except PlaywrightTimeout:
        # Try clicking the Chat nav link first
        try:
            await page.click('a[aria-label="Chat"]', timeout=5000)
            await page.wait_for_timeout(3000)
            await page.wait_for_selector(
                'textarea[placeholder="Message"]', timeout=10000
            )
            print("[nav] Navigated to chat")
        except Exception as e:
            print(f"[nav] Could not find chat: {e}")
            # Save debug screenshot
            await page.screenshot(path=str(OUTPUT_DIR / "debug_nav.png"))
            raise


# ── Tests ────────────────────────────────────────────────────────────────


async def test_single_voice(page):
    """Test 1: Single voice narration."""
    print("\n=== TEST 1: Single voice ===")
    msg = (
        'Generate voice audio: --voice "Dramatic Thundercloud" --speed 100 '
        '--format mp3 --text "She showed up at three in the morning with a '
        'suitcase in one hand and a court order in the other."'
    )
    return await run_tts(page, "test_single", msg, wait_secs=25)


async def test_multi_speaker(page):
    """Test 2: Multi-speaker dialogue with --speaker format."""
    print("\n=== TEST 2: Multi-speaker dialogue ===")
    msg = """Generate conversation:
--speaker Marcus=Dramatic Thundercloud
--speaker Elena=Calming Shawl
--speed 100
--format mp3
--text "Marcus: She showed up at three in the morning with a court order.
Elena: That woman has no shame.
Marcus: I told her she couldn't come in.
Elena: And what did she do?
Marcus: She smiled and said I had no choice." """
    return await run_tts(page, "test_dialog", msg, wait_secs=30)


async def test_emotion(page):
    """Test 3: Emotion via --turn-description (the correct mechanism)."""
    print("\n=== TEST 3: Emotion via --turn-description ===")
    msg = """Generate emotional conversation:
--speaker Marcus=Dramatic Thundercloud
--speaker Elena=Calming Shawl
--speaker-description "Marcus=intense, brooding narrator"
--speaker-description "Elena=empathetic, emotionally reactive"
--turn-description "1=calm, measured, setting the scene"
--turn-description "2=shocked whisper, disbelief"
--turn-description "3=rising anger, shouting in fury"
--turn-description "4=tearful, voice breaking"
--turn-description "5=bitter quiet laugh, resigned"
--turn-description "6=furious, explosive outrage"
--speed 100
--format mp3
--text "Marcus: She showed up at three in the morning with a suitcase and a court order.
Elena: No she didn't.
Marcus: I told her she couldn't come in! I said get out of my house!
Elena: And what did she do?
Marcus: She smiled and said I had no choice.
Elena: That woman has NO shame! NONE!" """
    return await run_tts(page, "test_emotion", msg, wait_secs=35)


async def main():
    from playwright.async_api import async_playwright

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as pw:
        ctx, page = await ensure_auth(pw)

        try:
            await open_voice_chat(page)

            results = {}
            results["single_voice"] = await test_single_voice(page)
            results["multi_speaker"] = await test_multi_speaker(page)
            results["emotion"] = await test_emotion(page)

            print("\n=== RESULTS ===")
            for name, passed in results.items():
                print(f"  {name}: {'PASS' if passed else 'FAIL'}")

            # List output files
            print("\n=== OUTPUT FILES ===")
            for f in sorted(OUTPUT_DIR.glob("*.mp3")):
                print(f"  {f.name}: {f.stat().st_size} bytes")

        finally:
            await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
