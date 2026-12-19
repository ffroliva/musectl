"""Drives the logged-in muse.ai web app in a headless browser."""

from __future__ import annotations

import asyncio
import base64
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from playwright.async_api import BrowserContext, Page, Response, async_playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from musectl.adapters.noise.bootstrap import AUTH_CHECK_PATH, authenticated
from musectl.adapters.session_store import (
    NO_SESSION,
    SESSION_DOMAINS,
    SessionStore,
    cookie_header,
    keep_session_domains,
)
from musectl.domain.conversation import (
    ChatChoice,
    ChatTarget,
    ConversationId,
    name_chat,
)
from musectl.domain.media import MAX_BYTES, Generated, MediaKind, Turn
from musectl.domain.problem import (
    NO_CHAT_DETAIL,
    MuseProblem,
    browser_unavailable,
    busy,
    capture_failed,
    generation_timeout,
    login_timeout,
    network,
    no_media,
    not_found,
    not_logged_in,
    page_changed,
    submit_unconfirmed,
    usage_unavailable,
)
from musectl.domain.usage import Usage, parse_usage

MUSE_URL = "https://muse.ai"
COMPOSER = 'textarea[data-hatch-composer-prehydration-input="true"]'
HISTORY_DONE = '[role="log"][data-initial-history-motion="complete"]'
WORKING = '[data-pel-click="chat_stop_response"], [data-pel-click="status_activity_stop_click"]'
FILE_INPUT = 'input[type="file"]'
_REMOVE = '[data-pel-click="chat_remove_attachment_click"]'
_SEND = (
    f':is(form:has({COMPOSER}) button[type="submit"], button[data-pel-click="chat_send_message"])'
    ':not([data-testid="hatch-inline-approval-card"] *, [role="log"] *)'
)
_HUNG = "the page stopped responding; nothing was sent"
_BUSY = "Muse is still answering another prompt"
# Send stays disabled (either form) until every attachment has uploaded.
_SEND_READY_JS = """selector => {
  const buttons = [...document.querySelectorAll(selector)].filter(b => b.checkVisibility());
  const [b] = buttons;
  return buttons.length === 1 && !b.disabled && b.getAttribute('aria-disabled') !== 'true';
}"""
# What makes a result card of each kind ready to open: audio has Play from the
# start; image and video cards are lazy and show their opener once in view.
_OPENER = {
    MediaKind.AUDIO: 'button:has(+ [role="slider"])',
    MediaKind.IMAGE: "button[data-hatch-thread-media]",
    MediaKind.VIDEO: '[role="button"][data-hatch-thread-media]',
}
PLACEHOLDER = '[data-testid="chat-video-placeholder"]'
VIEWER = "[data-hatch-media-lightbox]"  # not any dialog: others can come first
_CLOSE = 'button[data-pel-click="media_close"]'
THUMB_WIDTH = 498  # the viewer's gallery thumbnails; the opened image is wider

# Our user row, among the user rows after every baseline row. Row and prompt are
# compared as letters and digits only, lower-case, so markdown rendering and
# spacing do not matter. A candidate shows the head (the first line's first 40
# kept characters); ours is the first that shows the whole prompt. The
# 766-character row was measured in OKF-007; beyond that, truncation is an
# assumption. For a prompt longer than 766 characters, a lone candidate showing
# its start is taken. A lone shortened row cannot be distinguished from a
# same-prefix prompt sent by another tab (see KNOWN_ISSUES.md). A row's id changes
# while it saves, so it is found by position on every
# call, never by id. Its followers are the assistant rows up to the next user
# row. If no baseline row is left, the history was re-rendered and our turn
# cannot be told from an older one: nothing is ours.
_LOCATE = r"""(baseline, prompt) => {
  const norm = s => (s || '').toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
  const whole = norm(prompt);
  const head = norm(prompt.trim().split('\n')[0]).slice(0, 40);
  const rows = [...document.querySelectorAll('[data-message-id]')];
  const base = new Set(baseline);
  let start = rows.length;
  while (start > 0 && !base.has(rows[start - 1].dataset.messageId)) start--;
  if (start === 0 && base.size) return null;
  const candidates = rows.slice(start).filter(r => r.dataset.messageRole === 'user'
    && norm(r.innerText).includes(head));
  // Only a lone row can be a cut-off match, and only for prompts over 766 characters.
  const cut = r => { const t = norm(r.innerText); return whole.startsWith(t.slice(t.indexOf(head))); };
  const mine = candidates.find(r => norm(r.innerText).includes(whole))
    || ([...prompt].length > 766 && candidates.length === 1 && cut(candidates[0])
      ? candidates[0] : null);
  if (!mine) return null;
  const followers = [];
  for (const r of rows.slice(rows.indexOf(mine) + 1)) {
    if (r.dataset.messageRole === 'user') break;
    if (r.dataset.messageRole === 'assistant') followers.push(r);
  }
  return {mine, followers};
}"""

_WORKING_JS = f"""() => [...document.querySelectorAll('{WORKING}')]
  .some(b => b.checkVisibility())"""

# Our row's last result card of the asked kind, or undefined.
_OUR_CARD = f"""(baseline, prompt, kind) => {{
  const t = ({_LOCATE})(baseline, prompt);
  const sel = `[data-testid="hatch-chat-attachment-presentation-${{kind}}"]`;
  const cards = t ? t.followers.flatMap(r => [...r.querySelectorAll(sel)]) : [];
  return cards[cards.length - 1];
}}"""

_SNAPSHOT_JS = f"""([baseline, prompt, kind, opener]) => {{
  const t = ({_LOCATE})(baseline, prompt);
  const busy = r => !!r.querySelector('[aria-busy="true"]');
  const followers = t ? t.followers : [];
  const card = ({_OUR_CARD})(baseline, prompt, kind);
  if (card) card.scrollIntoView({{block: 'center'}});  // lazy cards render in view
  return {{
    found: !!t,
    mineBusy: !!t && busy(t.mine),
    replyBusy: followers.some(busy),
    card: !!card,
    ready: !!card && !!card.querySelector(opener)
      && !card.querySelector('{PLACEHOLDER}'),
    text: followers.map(r => r.innerText.trim()).filter(Boolean).join('\\n'),
    working: ({_WORKING_JS})(),
  }};
}}"""

# A reply can quote links, with or without a scheme; a detail never carries one.
# Read one whitespace-free token at a time with anchored, possessive patterns,
# so a long run of text is never backtracked over.
_TOKEN = re.compile(r"\S+")
_WWW = re.compile(r"\bwww\.\S")
_HOST_PATH = re.compile(r"(?<![\w.-])[\w.-]++/")  # a dotted run up to a slash
_WORD = re.compile(r"\w")


def _link_start(token: str) -> int | None:
    """Where the first link in ``token`` starts; a link runs to its end."""
    if "://" in token[1:-1]:
        return 0
    starts = [m.start() for m in [_WWW.search(token)] if m]
    for run in _HOST_PATH.finditer(token):
        # A host starts at the first word after the run's last "..", has a dot
        # and does not end with one.
        host = run.group()[:-1].rsplit("..", 1)[-1]
        word = _WORD.search(host)
        if word and "." in host[word.start() :] and not host.endswith("."):
            starts.append(run.end() - 1 - len(host) + word.start())
            break
    return min(starts, default=None)


def _unlink_token(match: re.Match[str]) -> str:
    token = match.group()
    at = _link_start(token)
    return token if at is None else token[:at] + "[link]"


def _unlink(text: str) -> str:
    """``text`` with each link, and the rest of its token, as ``[link]``."""
    return _TOKEN.sub(_unlink_token, text)


_B64 = r"""async ([src, limit]) => {
  let url;
  try { url = new URL(src); } catch { return '!refused:invalid source'; }
  // A blob URL carries the origin that made it; data: and file: sources never match.
  if (url.origin !== location.origin) return '!refused:foreign source';
  const blob = await (await fetch(src)).blob();
  if (blob.size > limit) return '!refused:larger than limit';
  const u = new Uint8Array(await blob.arrayBuffer());
  let s = '';
  for (let i = 0; i < u.length; i += 0x8000)
    s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
  return btoa(s);
}"""

# Play-capture, adapted from dtthaison/muse-mcp internal/musepage/page.go (MIT):
# a card has no <audio> until Play is pressed; Play loads a blob: URL into a
# page-wide player, which is paused and read from inside the page.
_CAPTURE_JS = f"""async ([baseline, prompt, kind, opener, tries, limit]) => {{
  const card = ({_OUR_CARD})(baseline, prompt, kind);
  const play = card && card.querySelector(opener);
  if (!play) return '';
  const srcOf = a => a.currentSrc || a.src || '';
  const before = new Set([...document.querySelectorAll('audio')].map(srcOf));
  play.click();
  let src = '';
  for (let i = 0; i < tries && !src; i++) {{
    await new Promise(r => setTimeout(r, 100));
    const a = [...document.querySelectorAll('audio')].find(
      a => srcOf(a).startsWith('blob:') && (!before.has(srcOf(a)) || !a.paused));
    if (a) {{ a.pause(); src = srcOf(a); }}
  }}
  return src ? await ({_B64})([src, limit]) : '';
}}"""

# Image and video: the card opens a viewer dialog holding the full file. The
# image viewer is a gallery of every chat image, so the opened one is told by
# size, never by alt: two prompts can give the same alt.
_VIEW_JS = f"""async ([baseline, prompt, kind, opener, tries, limit]) => {{
  const card = ({_OUR_CARD})(baseline, prompt, kind);
  const open = card && card.querySelector(opener);
  if (!open) return '';
  open.click();
  const viewer = () => document.querySelector('{VIEWER}');
  const full = () => {{
    const d = viewer();
    if (!d) return '';
    if (kind === 'video') {{
      const v = d.querySelector('video');
      return v ? v.currentSrc || v.src : '';
    }}
    const big = [...d.querySelectorAll('img')].filter(i => i.naturalWidth > {THUMB_WIDTH})
      .sort((a, b) => b.naturalWidth - a.naturalWidth)[0];
    return big ? big.currentSrc || big.src : '';
  }};
  try {{
    let src = '';
    for (let i = 0; i < tries && !src; i++) {{
      await new Promise(r => setTimeout(r, 100));
      src = full();
    }}
    return src ? await ({_B64})([src, limit]) : '';
  }} finally {{
    viewer()?.querySelector('{_CLOSE}')?.click();
  }}
}}"""


async def _first_page(ctx: BrowserContext) -> Page:
    """The context's open page, or a new one."""
    if ctx.pages:
        return ctx.pages[0]
    try:
        return await ctx.new_page()
    except PlaywrightError as exc:
        raise browser_unavailable("the browser did not open a page") from exc


@dataclass
class _Watch:
    """What one turn has shown so far, judged one page snapshot at a time."""

    deadline_s: float
    accept_s: float
    quiet_s: float
    start: float = 0.0
    accepted: bool = False
    card: bool = False
    quiet_text: str = ""
    quiet_since: float = 0.0

    def begin(self, now: float) -> None:
        self.start = self.quiet_since = now

    def ready(self, snap: dict[str, Any], now: float) -> bool:
        """True once our result can be captured; raises the turn's problem."""
        if not self._accept(snap, now):
            return False
        self.card = self.card or snap["card"]
        idle = not (snap["working"] or snap["mineBusy"] or snap["replyBusy"])
        late = now - self.start > self.deadline_s
        if snap["ready"] and (idle or late):
            return True
        if late and self.card:
            raise capture_failed("the result was still being prepared")
        if late:
            raise generation_timeout(f"no result within {self.deadline_s:g} s")
        # A card still being prepared is not a text-only reply.
        self._settle(snap["text"] if idle and not self.card else "", now)
        return False

    def _accept(self, snap: dict[str, Any], now: float) -> bool:
        """Whether our row has shown; too long without it is a problem."""
        self.accepted = self.accepted or (snap["found"] and not snap["mineBusy"])
        if not self.accepted and now - self.start > self.accept_s:
            raise submit_unconfirmed("the prompt did not show in the chat")
        return self.accepted

    def _settle(self, text: str, now: float) -> None:
        """A text-only reply unchanged for ``quiet_s`` is final."""
        if text != self.quiet_text:
            self.quiet_text, self.quiet_since = text, now
        elif text and now - self.quiet_since >= self.quiet_s:
            raise no_media(_unlink(text)[:200])


def _chat_path(target: ChatTarget) -> str:
    """The page path of ``target``; muse.ai serves side chats at ``/thread/<id>``."""
    if target is ChatChoice.MAIN:
        return "/"
    name = "new" if target is ChatChoice.NEW else target.value
    return "/thread/" + quote(name, safe="")


def _wrong_chat(target: ChatTarget) -> MuseProblem:
    if isinstance(target, ConversationId):
        # muse.ai shows the main chat for an id it does not know.
        return not_found(
            f"chat {target.value} did not open; check the id with `musectl chat list`"
        )
    return page_changed("a new side chat did not open")


def _side_chat(url: str, target: ChatTarget) -> ConversationId | None:
    """The side chat ``url`` shows after the turn, or None for the main chat."""
    if isinstance(target, ConversationId):
        return target
    match = re.fullmatch(r"/thread/([^/]+)", urlsplit(url).path)
    if target is ChatChoice.MAIN or match is None or match[1] == "new":
        return None
    try:
        return ConversationId.parse(unquote(match[1]))
    except MuseProblem:
        return None


class PlaywrightGateway:
    """``MuseGateway`` over Playwright."""

    # Class attributes so tests can shorten them.
    load_timeout_s = 20.0  # page, composer, history, Settings
    accept_timeout_s = 30.0  # until our user row shows
    quiet_s = 30.0  # audio: a text-only reply unchanged this long is final
    media_quiet_s = 180.0  # image and video: Muse may still be rendering
    poll_s = 0.5
    capture_timeout_s = 10.0  # audio: Play loads the file
    view_timeout_s = 60.0  # image and video: the viewer shows the file
    upload_timeout_s = 120.0  # attachments: until Send is enabled
    headless = False  # login only: the user signs in in a visible window
    session_domains = SESSION_DOMAINS  # login saves only these sites' data

    def __init__(self, store: SessionStore, url: str = MUSE_URL) -> None:
        self.store = store
        self.url = url

    async def _signed_in_state(self, ctx: BrowserContext) -> dict[str, Any]:
        origin = urljoin(self.url, "/")
        check_url = urljoin(origin, AUTH_CHECK_PATH)
        host = urlsplit(origin).hostname or ""
        previous = ""
        while True:
            cookies = await ctx.cookies(check_url)
            header = cookie_header(cookies, host)
            if (
                header
                and header != previous
                and await authenticated(header, origin, self.load_timeout_s)
            ):
                state = await ctx.storage_state()
                # The user may have switched accounts during the request.
                if cookie_header(await ctx.cookies(check_url), host) == header:
                    return cast(dict[str, Any], state)
                continue
            previous = header
            await asyncio.sleep(self.poll_s)

    async def login(self, timeout_s: float) -> tuple[list[str], list[str]]:
        # The profile outlives the browser: it is removed only after ctx.close().
        with self.store.login_profile() as profile:
            async with async_playwright() as pw:
                try:
                    ctx = await pw.chromium.launch_persistent_context(
                        str(profile), headless=self.headless
                    )
                except PlaywrightError as exc:
                    raise browser_unavailable("the browser did not start") from exc
                try:
                    page = await _first_page(ctx)
                    await self._goto(page)
                    try:
                        async with asyncio.timeout(timeout_s):
                            state = await self._signed_in_state(ctx)
                    except TimeoutError as exc:
                        raise login_timeout(
                            f"Muse did not confirm sign-in within {timeout_s:g} s"
                        ) from exc
                    except PlaywrightError as exc:
                        raise login_timeout(
                            "the window was closed before sign-in finished"
                        ) from exc
                    state, kept, dropped = keep_session_domains(
                        state, self.session_domains
                    )
                    if not state["cookies"] and not state["origins"]:
                        # An earlier saved session stays as it was.
                        raise not_logged_in(
                            "sign-in left no cookie or storage of "
                            f"{', '.join(self.session_domains)}; nothing was saved"
                        )
                    self.store.save(state)
                finally:
                    with suppress(PlaywrightError):
                        await ctx.close()
        return kept, dropped

    async def logout(self) -> bool:
        # File I/O off the event loop.
        return await asyncio.to_thread(self.store.delete)

    async def check_session(self) -> bool:
        if not self.store.exists():
            raise not_logged_in(NO_SESSION)
        async with self._page() as page:
            await self._goto(page)
            return await self._has_composer(page)

    async def generate(self, turn: Turn) -> Generated:
        if not self.store.exists():
            raise not_logged_in(NO_SESSION)
        async with self._page() as page:
            await self._open_chat(page, turn.chat)
            await self._await_history(page, turn.chat)
            # An unknown id falls back to the main chat before the history loads.
            await self._check_chat(page, turn.chat)
            if turn.files:
                await self._attach(page, turn.files)
            try:
                await page.fill(
                    COMPOSER, turn.prompt, timeout=self.load_timeout_s * 1000
                )
            except PlaywrightError as exc:
                raise page_changed("the message box could not be filled") from exc
            await self._await_send(page, len(turn.files))
            await self._check_chat(page, turn.chat)  # still there after the upload
            # Read last: a row another client adds during the upload is not ours.
            baseline = await self._message_ids(page)
            # From Enter on the prompt may be sent: never retry, never resend.
            try:
                try:
                    data = await self._await_media(page, turn, baseline)
                except PlaywrightError as exc:
                    raise submit_unconfirmed(
                        "the browser failed after the prompt was sent"
                    ) from exc
            except MuseProblem as exc:
                name_chat(exc, turn.chat, _side_chat(page.url, turn.chat))
                raise
            return Generated(data, _side_chat(page.url, turn.chat))

    async def _await_history(self, page: Page, chat: ChatTarget) -> None:
        """Wait for the chat's history; refuse when Muse is still answering."""
        try:
            # attached: an empty history (a new account) has no height.
            await page.wait_for_selector(
                HISTORY_DONE,
                state="attached",
                timeout=self.load_timeout_s * 1000,
            )
            # page.evaluate has no timeout: a hung renderer would hold the lock.
            async with asyncio.timeout(self.load_timeout_s):
                if await page.evaluate(_WORKING_JS):
                    raise busy(_BUSY)
        except PlaywrightError as exc:
            if isinstance(chat, ConversationId) and await self._lost(page, chat):
                raise _wrong_chat(chat) from exc
            raise page_changed("the chat history did not load") from exc
        except TimeoutError as exc:
            raise page_changed(_HUNG) from exc

    async def _message_ids(self, page: Page) -> list[str]:
        """The rows already in the chat, which cannot be this turn's."""
        try:
            async with asyncio.timeout(self.load_timeout_s):
                # Another client may have started a turn during the upload.
                if await page.evaluate(_WORKING_JS):
                    raise busy(_BUSY)
                return await page.eval_on_selector_all(
                    "[data-message-id]", "rs => rs.map(r => r.dataset.messageId)"
                )
        except (PlaywrightError, TimeoutError) as exc:
            raise page_changed(_HUNG) from exc

    async def read_usage(self) -> Usage:
        if not self.store.exists():
            raise not_logged_in(NO_SESSION)
        async with self._page() as page:
            await self._open_chat(page)
            return parse_usage(await self._settings_payload(page))

    @asynccontextmanager
    async def _page(self) -> AsyncGenerator[Page]:
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(headless=True)
            except PlaywrightError as exc:
                raise browser_unavailable("the browser did not start") from exc
            try:
                try:
                    ctx = await browser.new_context(
                        storage_state=str(self.store.state_path)
                    )
                except PlaywrightError as exc:
                    raise not_logged_in("the saved session cannot be read") from exc
                page = await _first_page(ctx)
                yield page
            finally:
                # A dead or hung browser must not replace or hold the problem.
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(browser.close(), self.load_timeout_s)

    async def _address(self, page: Page) -> tuple[str, bool]:
        """The page's path, and whether it shows the message box.

        Read from the page: page.url can lag a same-page address change.
        """
        try:
            async with asyncio.timeout(self.load_timeout_s):
                path, box = await page.evaluate(
                    "s => [location.pathname,"
                    " !!document.querySelector(s)?.checkVisibility()]",
                    COMPOSER,
                )
        except (PlaywrightError, TimeoutError) as exc:
            raise page_changed(_HUNG) from exc
        return path, box

    async def _check_chat(self, page: Page, target: ChatTarget) -> None:
        if target is not ChatChoice.MAIN:
            path, _ = await self._address(page)
            if path != _chat_path(target):
                raise _wrong_chat(target)

    async def _lost(self, page: Page, chat: ConversationId) -> bool:
        """Whether muse.ai left the chat ``chat`` names, or kept its address
        without a message box, as it does for an id not in its format."""
        path, box = await self._address(page)
        return path != _chat_path(chat) or not box

    async def _goto(self, page: Page, chat: ChatTarget = ChatChoice.MAIN) -> None:
        url = self.url
        if chat is not ChatChoice.MAIN:
            url = urlunsplit(urlsplit(url)._replace(path=_chat_path(chat)))
        try:
            await page.goto(url, wait_until="load", timeout=self.load_timeout_s * 1000)
        except PlaywrightError as exc:
            raise network("muse.ai did not load") from exc

    async def _has_composer(self, page: Page) -> bool:
        try:
            await page.wait_for_selector(COMPOSER, timeout=self.load_timeout_s * 1000)
        except PlaywrightTimeoutError:
            return False
        except PlaywrightError as exc:
            raise browser_unavailable(
                "the browser page failed before the chat opened"
            ) from exc
        return True

    async def _open_chat(self, page: Page, chat: ChatTarget = ChatChoice.MAIN) -> None:
        await self._goto(page, chat)
        if not await self._has_composer(page):
            # Measured: signed out, muse.ai moves to "/"; an id it cannot read
            # keeps its address and loses the message box.
            if isinstance(chat, ConversationId):
                path, _ = await self._address(page)
                if path == _chat_path(chat):
                    raise _wrong_chat(chat)
            raise not_logged_in(NO_CHAT_DETAIL)

    async def _attach(self, page: Page, files: tuple[Path, ...]) -> None:
        """Attach ``files``; ready once each shows its Remove button."""
        timeout_ms = self.load_timeout_s * 1000
        try:
            await page.set_input_files(FILE_INPUT, list(files), timeout=timeout_ms)
            await page.wait_for_function(
                f"n => document.querySelectorAll('{_REMOVE}').length === n",
                arg=len(files),
                timeout=timeout_ms,
            )
        except PlaywrightError as exc:
            raise page_changed("the attachments did not load") from exc

    async def _await_send(self, page: Page, files: int) -> None:
        """Require a recognized, enabled send control before pressing Enter."""
        try:
            await page.wait_for_function(
                _SEND_READY_JS,
                arg=_SEND,
                timeout=(self.upload_timeout_s if files else self.load_timeout_s)
                * 1000,
            )
        except PlaywrightTimeoutError as exc:
            if not files:
                raise page_changed(
                    "the Send button was not ready; nothing was sent"
                ) from exc
            if await self._count(page, _SEND):
                # Still disabled and nothing sent: a slow upload is worth a retry.
                raise network("the attachments did not finish uploading") from exc
            raise page_changed("the Send button was not found") from exc
        except PlaywrightError as exc:
            if not files:
                raise page_changed(
                    "the Send button could not be checked; nothing was sent"
                ) from exc
            raise network("the browser failed while the files uploaded") from exc
        if files and await self._count(page, _REMOVE) < files:
            raise page_changed("an attachment was dropped while uploading")

    async def _count(self, page: Page, selector: str) -> int:
        """Count elements before anything is sent, so a hung page cannot hang us."""
        try:
            async with asyncio.timeout(self.load_timeout_s):
                return await page.locator(selector).count()
        except (PlaywrightError, TimeoutError) as exc:
            raise page_changed(_HUNG) from exc

    def _capture_s(self, kind: MediaKind) -> float:
        return (
            self.capture_timeout_s if kind is MediaKind.AUDIO else self.view_timeout_s
        )

    async def _await_media(self, page: Page, turn: Turn, baseline: list[str]) -> bytes:
        args = [baseline, turn.prompt, turn.kind.value, _OPENER[turn.kind]]
        audio = turn.kind is MediaKind.AUDIO
        quiet_s = self.quiet_s if audio else self.media_quiet_s
        watch = _Watch(turn.deadline_s, self.accept_timeout_s, quiet_s)
        try:
            # page.evaluate has no timeout: a hung renderer would block for ever.
            async with asyncio.timeout(turn.deadline_s + self._capture_s(turn.kind)):
                await page.press(COMPOSER, "Enter")
                clock = asyncio.get_running_loop().time
                watch.begin(clock())
                while True:
                    snap: dict[str, Any] = await page.evaluate(_SNAPSHOT_JS, args)
                    if watch.ready(snap, clock()):
                        return await self._capture(page, turn.kind, args)
                    await asyncio.sleep(self.poll_s)
        except TimeoutError as exc:
            if watch.card:
                raise capture_failed("the result did not load in time") from exc
            if watch.accepted:
                raise generation_timeout(
                    f"no result within {turn.deadline_s:g} s"
                ) from exc
            raise submit_unconfirmed("the prompt was not confirmed in time") from exc

    async def _capture(self, page: Page, kind: MediaKind, args: list[Any]) -> bytes:
        tries = max(1, round(self._capture_s(kind) / 0.1))
        audio = kind is MediaKind.AUDIO
        try:
            b64: str = await page.evaluate(
                _CAPTURE_JS if audio else _VIEW_JS, [*args, tries, MAX_BYTES[kind]]
            )
        except PlaywrightError as exc:
            raise capture_failed(f"the {kind} could not be read") from exc
        if not b64:
            raise capture_failed(
                "Play did not load the audio" if audio else f"the {kind} did not open"
            )
        if b64.startswith("!refused:"):
            detail = (
                "the media is larger than the allowed limit"
                if "larger than" in b64
                else "the media source was refused"
            )
            raise capture_failed(detail)
        data = base64.b64decode(b64)
        if len(data) > MAX_BYTES[kind]:
            raise capture_failed("the decoded media is larger than the allowed limit")
        return data

    async def _settings_payload(self, page: Page) -> str:
        # The server action id changes on every Muse deploy, so match the
        # response by content rather than by request.
        found: asyncio.Future[str] = asyncio.get_running_loop().create_future()

        async def on_response(resp: Response) -> None:
            if found.done() or "text/x-component" not in (
                resp.headers.get("content-type") or ""
            ):
                return
            try:
                body = await resp.text()
            except PlaywrightError:  # the page closed after the answer was found
                return
            if '"subscription"' in body and not found.done():
                found.set_result(body)

        timeout_ms = self.load_timeout_s * 1000
        page.on("response", on_response)
        try:
            await page.locator(
                'button[data-pel-click="settings_menu_open_click"]'
            ).click(timeout=timeout_ms)
            menu = page.locator(
                '[role="menuitem"][data-pel-click="settings_nav_click"]'
            )
            await menu.click(timeout=timeout_ms)
        except PlaywrightError as exc:
            raise usage_unavailable("the Settings menu did not open") from exc
        try:
            return await asyncio.wait_for(found, self.load_timeout_s)
        except TimeoutError as exc:
            raise usage_unavailable(
                "Settings opened but no usage response arrived"
            ) from exc
