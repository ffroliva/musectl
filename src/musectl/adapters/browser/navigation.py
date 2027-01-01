"""Opens the browser and the chat pages; signs in, signs out and checks the session."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from typing import Any, cast
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from playwright.async_api import BrowserContext, Page, async_playwright
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from musectl.adapters.browser.selectors import COMPOSER
from musectl.adapters.noise.bootstrap import AUTH_CHECK_PATH, authenticated
from musectl.adapters.session_store import (
    NO_SESSION,
    SessionStore,
    cookie_header,
    keep_session_domains,
)
from musectl.domain.conversation import ChatChoice, ChatTarget, ConversationId
from musectl.domain.problem import (
    NO_CHAT_DETAIL,
    PROBLEM_BASE,
    MuseProblem,
    browser_unavailable,
    login_timeout,
    network,
    not_found,
    not_logged_in,
    page_changed,
    rate_limited,
)

MUSE_URL = "https://muse.ai"
_HUNG = "the page stopped responding; nothing was sent"
_SIGN_IN_REFUSED = (401, 403)
_TOO_MANY = 429
# Playwright leaves the sandbox off unless it is asked for. On Linux it needs user namespaces,
# which a container and some distributions refuse, and then the browser does not start.
SANDBOX = sys.platform != "linux"


async def _first_page(ctx: BrowserContext) -> Page:
    """The context's open page, or a new one."""
    if ctx.pages:
        return ctx.pages[0]
    try:
        return await ctx.new_page()
    except PlaywrightError as exc:
        raise browser_unavailable("the browser did not open a page") from exc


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


class Navigation:
    """The browser, its pages and the session. ``PlaywrightGateway`` sets the limits."""

    load_timeout_s: float
    poll_s: float
    headless: bool
    session_domains: tuple[str, ...]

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
                        str(profile), headless=self.headless, chromium_sandbox=SANDBOX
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

    async def _require_session(self, page: Page) -> None:
        _, message_box = await self._address(page)
        if not message_box:
            raise not_logged_in(NO_CHAT_DETAIL)

    @asynccontextmanager
    async def _page(self) -> AsyncGenerator[Page]:
        state = cast(Any, self.store.read())
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(
                    headless=True, chromium_sandbox=SANDBOX
                )
            except PlaywrightError as exc:
                raise browser_unavailable("the browser did not start") from exc
            try:
                try:
                    ctx = await browser.new_context(storage_state=state)
                except PlaywrightError as exc:
                    raise not_logged_in.not_sent(
                        "the saved session cannot be read"
                    ) from exc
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
