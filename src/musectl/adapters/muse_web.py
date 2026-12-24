"""Drives the logged-in muse.ai web app in a headless browser."""

from __future__ import annotations

import asyncio
import base64
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

from playwright.async_api import (
    BrowserContext,
    JSHandle,
    Locator,
    Page,
    Response,
    async_playwright,
)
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
from musectl.domain.account_settings import (
    SECTIONS,
    AccountSettings,
    SettingChange,
    parse_account_settings,
    section_is_read,
)
from musectl.domain.chat_send import ChatPrompt, ChatReply
from musectl.domain.conversation import (
    ChatChoice,
    ChatTarget,
    ConversationId,
    name_chat,
)
from musectl.domain.media import MAX_BYTES, Generated, MediaKind, Turn
from musectl.domain.problem import (
    NO_CHAT_DETAIL,
    PROBLEM_BASE,
    MuseProblem,
    ambiguous_result,
    browser_unavailable,
    busy,
    capture_failed,
    generation_timeout,
    invalid_input,
    login_timeout,
    network,
    no_media,
    not_found,
    not_logged_in,
    page_changed,
    quota_exhausted,
    rate_limited,
    submit_unconfirmed,
    usage_unavailable,
    write_unconfirmed,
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
_SIGN_IN_REFUSED = (401, 403)
_TOO_MANY = 429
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
_ANY_MEDIA = '[data-testid^="hatch-chat-attachment-presentation-"]'
VIEWER = "[data-hatch-media-lightbox]"  # not any dialog: others can come first
_CLOSE = 'button[data-pel-click="media_close"]'
# The notice of a reached media limit (OKF-011): a presentation row that begins with these
# words, after its hidden speaker label. Muse can quote the words in an ordinary answer.
_NOTICE = '[data-message-has-presentation="true"]'
_LIMIT = re.compile(
    r"(?:\A|\0)(?:[^\n:]{1,40}:\s*\n\s*)?You['’]ve reached your ([a-z ]{1,40} limit)\b",
    re.IGNORECASE,
)
THUMB_WIDTH = 498  # the viewer's gallery thumbnails; the opened image is wider

# The redacted turn has a separate, copy-excluded speaker label and a single
# prompt paragraph. Never infer a label from the prompt's language or punctuation.
_LOCATE = r"""(base, prompt, kind) => {
  const rows = [...document.querySelectorAll('[data-message-id], [data-message-role="user"]')];
  let start = rows.length;
  while (start > 0 && !base.has(rows[start - 1].dataset.messageId)) start--;
  if (start === 0 && base.size) return null;
  const lf = text => text.replace(/\r\n?/g, '\n');
  const matches = rows.slice(start).filter(r => {
    if (r.dataset.messageRole !== 'user') return false;
    const boxes = r.querySelectorAll('[aria-busy]');
    if (boxes.length !== 1 || !prompt) return false;
    const nodes = [...boxes[0].childNodes];
    if (nodes[0]?.matches?.('span[data-copy-exclude="true"]')) nodes.shift();
    const [body, ...attachments] = nodes;
    return body?.matches?.('p[dir="auto"]') && !body.childElementCount &&
      lf(body.textContent) === lf(prompt) && attachments.every(node => node.nodeName === 'IMG');
  });
  if (matches.length !== 1 || !matches[0].dataset.messageId) return null;
  const [mine] = matches;
  const followers = [];
  for (const r of rows.slice(rows.indexOf(mine) + 1)) {
    if (r.dataset.messageRole === 'user') break;
    if (r.dataset.messageRole === 'assistant') followers.push(r);
  }
  const sel = kind ? `[data-testid="hatch-chat-attachment-presentation-${kind}"]` : null;
  const card = sel ? followers.flatMap(r => [...r.querySelectorAll(sel)]).at(-1) : undefined;
  return {mine, followers, card};
}"""

_WORKING_JS = f"""() => [...document.querySelectorAll('{WORKING}')]
  .some(b => b.checkVisibility())"""

# A handle keeps node identity across polls without exposing state on the page.
_TRACK_JS = f"""([baseline, prompt, kind, opener]) => {{
  const base = new Set(baseline);
  const locate = () => ({_LOCATE})(base, prompt, kind);
  const busy = r => !!r.querySelector('[aria-busy="true"]');
  let accepted, selected;
  return {{
    snapshot() {{
      const {{mine, followers = [], card}} = locate() || {{}};
      if (accepted && accepted !== mine) {{
        // A new chat is redrawn when it gets its address: the row is gone for a
        // moment, then back as a new node with the same message id.
        const id = accepted.dataset.messageId;
        if (!mine && ![...document.querySelectorAll('[data-message-id]')]
            .some(r => r.dataset.messageId === id)) return {{gone: true}};
        if (mine?.dataset.messageId !== id) return {{conflict: true}};
      }}
      // Once accepted, follow a redrawn node even while it is busy.
      if (mine && (accepted || !busy(mine))) accepted = mine;
      selected = card;
      if (card) card.scrollIntoView({{block: 'center'}});
      const textRows = followers
        .filter(r => !r.querySelector('{_ANY_MEDIA}'))
        .map(r => r.innerText.trim())
        .filter(Boolean);
      return {{
        accepted: !!accepted,
        idle: !!mine && !busy(mine) && !followers.some(busy) && !({_WORKING_JS})(),
        card: !!card,
        ready: !!card && !!card.querySelector(opener)
          && !card.querySelector('{PLACEHOLDER}'),
        media: followers.some(r => !!r.querySelector('{_ANY_MEDIA}')),
        text: textRows.join(kind ? '\\n' : '\\n\\n'),
        notice: followers.filter(r => r.matches('{_NOTICE}')).map(r => r.innerText.trim()).join('\\0'),
      }};
    }},
    capture(read, tries, limit) {{
      const current = () => {{
        const turn = locate();
        return turn?.mine === accepted && turn?.card === selected;
      }};
      return read(selected, opener, kind, current, tries, limit);
    }},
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
_CAPTURE_JS = f"""async (card, opener, kind, current, tries, limit) => {{
  const audio = kind === 'audio';
  const srcOf = a => a.currentSrc || a.src || '';
  const players = () => [...document.querySelectorAll('audio')];
  const before = new Set(audio ? players().map(srcOf) : []);
  const viewer = () => document.querySelector('{VIEWER}');
  if (audio ? players().some(a => !a.paused) : viewer()) return '!ambiguous';
  const lost = Promise.withResolvers();
  let chosen, src, gallery, conflict = false;
  const candidates = () => {{
    if (audio) return players().filter(a => srcOf(a).startsWith('blob:') &&
      (a === chosen || !before.has(srcOf(a)) || !a.paused));
    // The image gallery also shows thumbnails of earlier results.
    if (kind === 'video') return document.querySelectorAll('{VIEWER} video');
    // The first opening shows a full-size preview outside the slide, then drops it.
    const images = [...document.querySelectorAll('{VIEWER} [role="group"] img')];
    // Existing lazy thumbnails can stay unloaded. A new unmeasured source
    // during the read could be another full image.
    if (!chosen) gallery = new Map(images.map(image => [image, image.src]));
    return images.filter(image => image.naturalWidth > {THUMB_WIDTH} ||
      (!image.naturalWidth && gallery.get(image) !== image.src));
  }};
  const check = () => {{
    const sources = candidates();
    if (!current() || sources.length > 1 ||
        (chosen && (sources[0] !== chosen || srcOf(chosen) !== src))) {{
      conflict = true;
      lost.resolve('!ambiguous');
    }}
    if (!chosen && !conflict && sources[0] && srcOf(sources[0])) {{
      chosen = sources[0];
      src = srcOf(chosen);
      if (audio) chosen.pause();
    }}
  }};
  if (!current()) return '!ambiguous';
  const open = card.querySelector(opener);
  if (!open) return '';
  const observer = new MutationObserver(check);
  observer.observe(document, {{subtree: true, childList: true, characterData: true,
    attributeFilter: ['data-message-id', 'data-message-role', 'data-testid', 'dir',
      'aria-busy', 'data-copy-exclude', 'src', 'data-hatch-media-lightbox']}});
  try {{
    open.click();
    for (let i = 0; i < tries && !src && !conflict; i++) {{
      await new Promise(r => setTimeout(r, 100));
      check();
    }}
    if (conflict) return '!ambiguous';
    if (!src) return '';
    const data = await Promise.race([({_B64})([src, limit]), lost.promise]);
    check();
    return conflict ? '!ambiguous' : data;
  }} catch (error) {{
    check();
    if (conflict) return '!ambiguous';
    throw error;
  }} finally {{
    observer.disconnect();
    if (!audio) viewer()?.querySelector('{_CLOSE}')?.click();
  }}
}}"""


# What one Settings section shows. Returned only for the controls the section needs:
# General also holds plan data.
_SECTION_JS = """(dialog, section) => {
  const all = s => [...dialog.querySelectorAll(s)];
  const named = e => document.getElementById(e.getAttribute('aria-labelledby'));
  const text = e => e.getAttribute('aria-label') || (named(e) ?? e).textContent.trim();
  const switches = () => all('[role="switch"]').map(
    e => [text(e), e.getAttribute('aria-checked')]);
  const radios = () => all('input[type="radio"]');
  switch (section) {
    case 'General':
      return {checked: radios().filter(e => e.checked).map(e => text(e) || e.value)};
    case 'Browser': return {buttons: all('button').map(text)};
    case 'Permissions': return {radios: radios()
      .filter(e => ['auto_allow', 'always_ask'].includes(e.value))
      .map(e => [all('h2').filter(h => h.compareDocumentPosition(e)
        & Node.DOCUMENT_POSITION_FOLLOWING).pop()?.textContent.trim(), e.value, e.checked])};
    case 'Data controls': return {switches: switches()};
    default: return {switches: switches(),
      lines: dialog.innerText.split('\\n').map(l => l.trim()).filter(Boolean)};
  }
}"""


def _exact(text: str) -> re.Pattern[str]:
    return re.compile(rf"^\s*{re.escape(text)}\s*$")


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
    text_reply: bool = False
    start: float = 0.0
    accepted: bool = False
    card: bool = False
    quiet_text: str = ""
    quiet_media: bool = False
    quiet_since: float = 0.0
    gone_since: float | None = None

    def begin(self, now: float) -> None:
        self.start = self.quiet_since = now

    def ready(self, snap: dict[str, Any], now: float) -> bool:
        """True once our result can be captured; raises the turn's problem."""
        if not self._accept(snap, now):
            return False
        if self.text_reply:
            return self._text_ready(snap, now)
        self.card = self.card or snap["card"]
        idle = snap["idle"]
        late = now - self.start > self.deadline_s
        if snap["ready"] and (idle or late):
            return True
        if late:
            raise self.timeout_problem("the result was still being prepared")
        if idle and not self.card:
            self._check_limit(snap)
        # A card still being prepared is not a text-only reply.
        self._settle(snap["text"] if idle and not self.card else "", now)
        return False

    def _check_limit(self, snap: dict[str, Any]) -> None:
        if limit := _LIMIT.search(snap.get("notice", "")):
            raise quota_exhausted(
                f"Muse reports that the {limit[1]} is reached; it shows no reset time"
            )

    def _text_ready(self, snap: dict[str, Any], now: float) -> bool:
        idle = snap["idle"]
        if idle:
            self._check_limit(snap)
        if self._settle_reply(
            snap["text"] if idle else "", bool(snap.get("media")) and idle, now
        ):
            return True
        if now - self.start > self.deadline_s:
            raise self.timeout_problem("the result was still being prepared")
        return False

    def _settle_reply(self, text: str, media: bool, now: float) -> bool:
        if (text, media) != (self.quiet_text, self.quiet_media):
            self.quiet_text, self.quiet_media, self.quiet_since = text, media, now
            return False
        return (bool(text) or media) and now - self.quiet_since >= self.quiet_s

    def timeout_problem(self, card_detail: str) -> MuseProblem:
        if self.card:
            return capture_failed(card_detail)
        if self.accepted:
            detail = (
                f"no complete reply within {self.deadline_s:g} s; the message may have been sent"
                if self.text_reply
                else f"no result within {self.deadline_s:g} s"
            )
            return generation_timeout(detail)
        detail = (
            "the message was not confirmed in time; it may have been sent"
            if self.text_reply
            else "the prompt was not confirmed in time"
        )
        return submit_unconfirmed(detail)

    def _accept(self, snap: dict[str, Any], now: float) -> bool:
        """Whether our row has shown; too long without it is a problem."""
        if not snap.get("gone"):
            self.gone_since = None
        elif self.gone_since is None:
            self.gone_since = now
        away = 0.0 if self.gone_since is None else now - self.gone_since
        # A redrawn row is back at once; one that stays away is not ours to read.
        late = self.gone_since is not None and now - self.start > self.deadline_s
        if snap.get("conflict") or away > self.accept_s or late:
            raise ambiguous_result("the accepted prompt no longer has a unique match")
        if self.gone_since is not None:
            self.quiet_text = ""  # the quiet time starts again when the row is back
            self.quiet_media = False
            return False
        self.accepted = snap["accepted"]
        if not self.accepted and now - self.start > self.accept_s:
            detail = (
                "the chat did not show a unique full message match; "
                "the message may have been sent"
                if self.text_reply
                else "the chat did not show a unique full prompt match"
            )
            raise submit_unconfirmed(detail)
        return self.accepted

    def _settle(self, text: str, now: float) -> None:
        """A text-only reply unchanged for ``quiet_s`` is final."""
        if text != self.quiet_text:
            self.quiet_text, self.quiet_since = text, now
        elif text and now - self.quiet_since >= self.quiet_s:
            raise no_media(_unlink(text)[:200])


def _refuse_blocked(status: int | None) -> None:
    """Stop at a page load Muse refused or failed, even if the page shows the chat."""
    detail = f"Muse answered the page load with HTTP status {status}"
    if status == _TOO_MANY:
        raise rate_limited.not_sent(detail)
    if status in _SIGN_IN_REFUSED:
        raise not_logged_in.not_sent(detail)
    if status is not None and status >= 500:
        raise network.not_sent(detail)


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


def _setting_control(dialog: Locator, change: SettingChange) -> Locator:
    if change.name.endswith("_permission"):
        # Both permissions offer the same two values; the heading above tells them apart.
        return dialog.locator(
            f'xpath=.//input[@type="radio"][@value="{change.value}"]'
            f'[preceding::h2[1][normalize-space()="{change.label}"]]'
        )
    if isinstance(change.value, bool):
        # A click flips the switch, so only one that is not there yet may match.
        return dialog.get_by_role(
            "switch", name=change.label, exact=True, checked=not change.value
        )
    return dialog.get_by_role("radio", name=change.label, exact=True)


class PlaywrightGateway:
    """``MuseGateway`` over Playwright."""

    # Class attributes so tests can shorten them.
    load_timeout_s = 20.0  # page, composer, history, Settings
    # Muse showed the controls of a Settings section up to 7 s after its heading (OKF-012).
    section_timeout_s = 10.0
    sections_timeout_s = 30.0  # all sections of Settings together
    accept_timeout_s = 30.0  # until our user row shows
    quiet_s = 30.0  # audio: a text-only reply unchanged this long is final
    media_quiet_s = 180.0  # image and video: Muse may still be rendering
    reply_quiet_s = 3.0  # chat send: an idle reply unchanged this long is final
    poll_s = 0.5
    capture_timeout_s = 10.0  # audio: Play loads the file
    view_timeout_s = 60.0  # image and video: the viewer shows the file
    upload_timeout_s = 120.0  # attachments: until Send is enabled
    headless = False  # login only: the user signs in in a visible window
    session_domains = SESSION_DOMAINS  # login saves only these sites' data

    def __init__(self, store: SessionStore, url: str = MUSE_URL) -> None:
        self.store = store
        self.url = url
        self._login_error = ""  # why the last sign-in check got no answer

    async def _signed_in_state(self, ctx: BrowserContext) -> dict[str, Any]:
        origin = urljoin(self.url, "/")
        check_url = urljoin(origin, AUTH_CHECK_PATH)
        host = urlsplit(origin).hostname or ""
        previous = ""
        self._login_error = ""
        while True:
            cookies = await ctx.cookies(check_url)
            header = cookie_header(cookies, host)
            try:
                if (
                    header
                    and header != previous
                    and await authenticated(header, origin, self.load_timeout_s)
                ):
                    state = await ctx.storage_state()
                    # The user may have switched accounts during the request.
                    if cookie_header(await ctx.cookies(check_url), host) == header:
                        return cast(dict[str, Any], state)
                    header = ""  # check these cookies again if they come back
                previous = header
                self._login_error = ""
            except MuseProblem as exc:
                if exc.problem.type != PROBLEM_BASE + network.slug:
                    raise
                # One lost request must not cost the sign-in: ask again.
                self._login_error = f"; the last check failed: {exc.problem.detail}"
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
                    status = await self._goto(page)
                    if status == _TOO_MANY:  # a 401 or 403 is what the user signs in at
                        _refuse_blocked(status)
                    try:
                        async with asyncio.timeout(timeout_s):
                            state = await self._signed_in_state(ctx)
                    except TimeoutError as exc:
                        raise login_timeout(
                            f"Muse did not confirm sign-in within {timeout_s:g} s"
                            f"{self._login_error}"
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
            _refuse_blocked(await self._goto(page))
            return await self._has_composer(page)

    async def _prepare_turn(
        self,
        page: Page,
        prompt: str,
        chat: ChatTarget,
        files: tuple[Path, ...] = (),
    ) -> list[str]:
        await self._open_chat(page, chat)
        await self._await_history(page, chat)
        # An unknown id falls back to the main chat before the history loads.
        await self._check_chat(page, chat)
        if files:
            await self._attach(page, files)
        try:
            await page.fill(COMPOSER, prompt, timeout=self.load_timeout_s * 1000)
        except PlaywrightError as exc:
            raise page_changed("the message box could not be filled") from exc
        await self._await_send(page, len(files))
        await self._check_chat(page, chat)  # still there after the upload
        # Read last: a row another client adds during the upload is not ours.
        return await self._message_ids(page)

    async def generate(self, turn: Turn) -> Generated:
        if not self.store.exists():
            raise not_logged_in(NO_SESSION)
        async with self._page() as page:
            baseline = await self._prepare_turn(
                page, turn.prompt, turn.chat, turn.files
            )
            # From Enter on the prompt may be sent: never retry, never resend.
            try:
                try:
                    data = await self._await_media(page, turn, baseline)
                except PlaywrightError as exc:
                    raise submit_unconfirmed(
                        "the browser failed after the prompt was sent"
                    ) from exc
            except MuseProblem as exc:
                chat = _side_chat(page.url, turn.chat)  # before Settings opens
                if exc.problem.type == PROBLEM_BASE + no_media.slug:
                    await self._check_quota(page, exc)
                name_chat(exc, turn.chat, chat)
                raise
            return Generated(data, _side_chat(page.url, turn.chat))

    async def send_message(self, prompt: ChatPrompt) -> ChatReply:
        if not self.store.exists():
            raise not_logged_in(NO_SESSION)
        async with self._page() as page:
            baseline = await self._prepare_turn(page, prompt.text, prompt.chat)
            # From Enter on the message may be sent: never retry, never resend.
            try:
                try:
                    text, media = await self._await_reply(page, prompt, baseline)
                except PlaywrightError as exc:
                    raise submit_unconfirmed(
                        "the browser failed after the message was sent"
                    ) from exc
            except MuseProblem as exc:
                name_chat(exc, prompt.chat, _side_chat(page.url, prompt.chat))
                raise
            return ChatReply(text, _side_chat(page.url, prompt.chat), media)

    async def _check_quota(self, page: Page, exc: MuseProblem) -> None:
        """Read usage once, to tell a used-up quota from another text reply.

        The prompt is sent: a failed read leaves ``exc`` as it is.
        """
        try:
            async with asyncio.timeout(self.load_timeout_s):
                usage = parse_usage(await self._settings_payload(page))
            if usage.exhausted:
                # Muse's reply is left out: --no-content-reads need not withhold it.
                exc.problem = quota_exhausted(usage.used_up_detail).problem
            else:
                exc.problem = replace(
                    exc.problem,
                    detail=f"{exc.problem.detail}; quota status: {usage.quota_status}",
                )
        except Exception:  # noqa: BLE001 - no read may replace a sent prompt's problem
            return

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

    async def read_account_settings(self) -> AccountSettings:
        if not self.store.exists():
            raise not_logged_in(NO_SESSION)
        async with self._page() as page:
            await self._open_chat(page)
            return parse_account_settings(await self._settings_sections(page))

    async def change_account_setting(self, change: SettingChange) -> str | bool:
        if not self.store.exists():
            raise not_logged_in(NO_SESSION)
        clicked = False
        cause: Exception | None = None
        try:
            async with self._page() as page:
                old = await self._read_setting(page, change)
                if old is None:
                    raise page_changed(
                        f"{change.name} could not be read; nothing changed"
                    )
                if old == change.value:
                    return old
                wait_ms = self.section_timeout_s * 1000
                try:
                    control = await self._shown_control(page, change, wait_ms)
                    # Strict: two such controls are an error, not a choice.
                    await control.wait_for(state="attached", timeout=wait_ms)
                except PlaywrightError as exc:
                    raise page_changed(
                        f"the control of {change.name} was not found; nothing changed"
                    ) from exc
                clicked = True
                # Sent to the control itself: an element over it cannot receive it.
                await control.dispatch_event("click", timeout=wait_ms)
                # This browser stays open: Muse saves a change after it shows (OKF-012).
                if await self._reads_back(change):
                    return old
        except Exception as exc:
            if not clicked:
                raise
            cause = exc
        raise write_unconfirmed(
            f"{change.name} did not read back as changed; see `musectl settings show`"
        ) from cause

    async def _shown_control(
        self, page: Page, change: SettingChange, wait_ms: float
    ) -> Locator:
        """The control that makes ``change``, once the clicks that show it are done."""
        dialog = page.locator('[role="dialog"]').last
        if change.name.startswith("browser."):
            name = f"{change.label}, "
            await dialog.get_by_role("button", name=name).click(timeout=wait_ms)
            return page.get_by_role("menuitem", name=str(change.value), exact=True)
        if change.name != "voice":
            return _setting_control(dialog, change)
        await (
            dialog.locator('[role="button"]')
            .filter(has_text=re.compile(r"^\s*Voice"))
            .click(timeout=wait_ms)
        )
        # The picker shows the first voices only; its search finds the others.
        rows = dialog.locator('[data-testid="voice-catalog-option-row"]')
        await rows.first.wait_for(timeout=wait_ms)
        await dialog.locator('input[type="search"]').fill(change.label, timeout=wait_ms)
        # shortcut: a second voice with the name that only the search finds is not seen;
        # wait for the search result if catalog names stop being unique (OKF-002).
        row = rows.filter(
            has=page.get_by_role(
                "button", name=f"Play preview of {change.label}", exact=True
            )
        )
        try:
            await row.first.wait_for(timeout=wait_ms)
        except PlaywrightTimeoutError as exc:
            await self._require_session(page)
            raise invalid_input(
                f"Muse shows no voice named {change.label!r}; nothing changed. "
                "`musectl voice list --search` finds the names"
            ) from exc
        return row.locator('input[type="radio"]')

    async def _reads_back(self, change: SettingChange) -> bool:
        """Whether a new browser shows the change; tried twice, as reading changes nothing."""
        for _ in range(2):
            with suppress(MuseProblem, PlaywrightError, TimeoutError):
                async with self._page() as page:
                    if await self._read_setting(page, change) == change.value:
                        return True
        return False

    async def _read_setting(self, page: Page, change: SettingChange) -> Any:
        await self._open_chat(page)
        raw = await self._settings_sections(page, (change.section,))
        return parse_account_settings(raw).value(change.name)

    async def _settings_sections(
        self, page: Page, names: Iterable[str] = SECTIONS
    ) -> dict[str, dict[str, Any]]:
        """Show each section and read it; one that does not show is left out.

        Clicks the Settings menu and the section names, and nothing else.
        """
        dialog = page.locator('[role="dialog"]').last
        buttons = {
            name: dialog.locator("button").filter(has_text=_exact(name))
            for name in names
        }
        any_button = next(iter(buttons.values()))
        for button in buttons.values():
            any_button = any_button.or_(button)
        try:
            await self._open_settings(page)
            await any_button.first.wait_for(timeout=self.load_timeout_s * 1000)
        except PlaywrightError as exc:
            raise page_changed("no section of the Settings dialog showed") from exc
        found: dict[str, dict[str, Any]] = {}
        wait_ms = self.section_timeout_s * 1000
        with suppress(TimeoutError):
            async with asyncio.timeout(self.sections_timeout_s):
                for name, button in buttons.items():
                    heading = dialog.locator("h2").filter(has_text=_exact(name))
                    try:
                        # Strict: two buttons with the name are an error, not a choice.
                        await button.click(timeout=wait_ms)
                        await heading.wait_for(timeout=wait_ms)
                        found[name] = await self._settled_section(dialog, name)
                    except PlaywrightError:
                        await self._require_session(page)
        if len(found) < len(buttons):
            await self._require_session(page)
        return found

    async def _require_session(self, page: Page) -> None:
        _, message_box = await self._address(page)
        if not message_box:
            raise not_logged_in(NO_CHAT_DETAIL)

    async def _settled_section(self, dialog: Locator, name: str) -> dict[str, Any]:
        """Read a section whose controls can show after its heading (OKF-012)."""
        clock = asyncio.get_running_loop().time
        end = clock() + self.section_timeout_s
        while True:
            raw = await dialog.evaluate(
                _SECTION_JS, name, timeout=self.section_timeout_s * 1000
            )
            if section_is_read(name, raw) or clock() > end:
                return raw
            await asyncio.sleep(0.1)

    async def _open_settings(self, page: Page) -> None:
        """The two clicks that open Settings; raises PlaywrightError."""
        timeout_ms = self.load_timeout_s * 1000
        await page.locator('button[data-pel-click="settings_menu_open_click"]').click(
            timeout=timeout_ms
        )
        menu = page.locator('[role="menuitem"][data-pel-click="settings_nav_click"]')
        await menu.click(timeout=timeout_ms)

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

    async def _goto(self, page: Page, chat: ChatTarget = ChatChoice.MAIN) -> int | None:
        """Load the chat page; returns the HTTP status, if the load had a response."""
        url = self.url
        if chat is not ChatChoice.MAIN:
            url = urlunsplit(urlsplit(url)._replace(path=_chat_path(chat)))
        try:
            response = await page.goto(
                url, wait_until="load", timeout=self.load_timeout_s * 1000
            )
        except PlaywrightError as exc:
            raise network("muse.ai did not load") from exc
        return response.status if response else None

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
        _refuse_blocked(await self._goto(page, chat))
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

    async def _await_turn[T](
        self,
        page: Page,
        args: list[Any],
        watch: _Watch,
        finish: Callable[[JSHandle], Awaitable[T]],
        extra_s: float = 0.0,
    ) -> T:
        """Press Enter, wait until ``watch`` is ready and return what ``finish`` reads."""
        try:
            # page.evaluate has no timeout: a hung renderer would block for ever.
            async with asyncio.timeout(watch.deadline_s + extra_s):
                tracker = await page.evaluate_handle(_TRACK_JS, args)
                await page.press(COMPOSER, "Enter")
                clock = asyncio.get_running_loop().time
                watch.begin(clock())
                while True:
                    snap: dict[str, Any] = await page.evaluate(
                        "t => t.snapshot()", tracker
                    )
                    if watch.ready(snap, clock()):
                        return await finish(tracker)
                    await asyncio.sleep(self.poll_s)
        except TimeoutError as exc:
            raise watch.timeout_problem("the result did not load in time") from exc

    async def _await_media(self, page: Page, turn: Turn, baseline: list[str]) -> bytes:
        args = [baseline, turn.prompt, turn.kind.value, _OPENER[turn.kind]]
        audio = turn.kind is MediaKind.AUDIO
        quiet_s = self.quiet_s if audio else self.media_quiet_s
        watch = _Watch(turn.deadline_s, self.accept_timeout_s, quiet_s)
        return await self._await_turn(
            page,
            args,
            watch,
            lambda tracker: self._capture(page, turn.kind, [tracker]),
            self._capture_s(turn.kind),
        )

    async def _await_reply(
        self, page: Page, prompt: ChatPrompt, baseline: list[str]
    ) -> tuple[str, bool]:
        watch = _Watch(
            prompt.timeout_s,
            self.accept_timeout_s,
            self.reply_quiet_s,
            text_reply=True,
        )

        async def settled(_: JSHandle) -> tuple[str, bool]:
            return watch.quiet_text, watch.quiet_media

        return await self._await_turn(
            page, [baseline, prompt.text, None, None], watch, settled
        )

    async def _capture(self, page: Page, kind: MediaKind, args: list[Any]) -> bytes:
        tries = max(1, round(self._capture_s(kind) / 0.1))
        try:
            b64: str = await page.evaluate(
                f"([t,n,max]) => t.capture({_CAPTURE_JS}, n, max)",
                [*args, tries, MAX_BYTES[kind]],
            )
        except PlaywrightError as exc:
            raise capture_failed(f"the {kind} could not be read") from exc
        if b64 == "!ambiguous":
            raise ambiguous_result("the turn, card or media source became ambiguous")
        if not b64:
            raise capture_failed(
                "Play did not load the audio"
                if kind is MediaKind.AUDIO
                else f"the {kind} did not open"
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
        limited = False

        async def on_response(resp: Response) -> None:
            nonlocal limited
            # A 429 has no body to match, and another server action can draw one
            # too: it counts only if no usage arrives.
            if resp.status == _TOO_MANY and "next-action" in resp.request.headers:
                limited = True
                return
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

        page.on("response", on_response)
        try:
            await self._open_settings(page)
        except PlaywrightError as exc:
            raise usage_unavailable("the Settings menu did not open") from exc
        try:
            return await asyncio.wait_for(found, self.load_timeout_s)
        except TimeoutError as exc:
            if limited:
                raise rate_limited.not_sent(
                    "Muse answered a Settings request with HTTP status 429"
                ) from exc
            raise usage_unavailable(
                "Settings opened but no usage response arrived"
            ) from exc
