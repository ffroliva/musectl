"""Reads the account's usage and Settings, and changes one setting."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from contextlib import suppress
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page, Response
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from musectl.adapters.browser.navigation import _TOO_MANY, Navigation
from musectl.adapters.browser.selectors import _SECTION_JS
from musectl.adapters.session_store import NO_SESSION
from musectl.domain.account_settings import (
    SECTIONS,
    AccountSettings,
    SettingChange,
    parse_account_settings,
    section_is_read,
)
from musectl.domain.problem import (
    MuseProblem,
    invalid_input,
    not_logged_in,
    page_changed,
    rate_limited,
    usage_unavailable,
    write_unconfirmed,
)
from musectl.domain.usage import Usage, parse_usage


def _exact(text: str) -> re.Pattern[str]:
    return re.compile(rf"^\s*{re.escape(text)}\s*$")


def _limited_action(resp: Response) -> bool:
    return resp.status == _TOO_MANY and "next-action" in resp.request.headers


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


class AccountPages(Navigation):
    """The Settings dialog and the usage it loads."""

    section_timeout_s: float
    sections_timeout_s: float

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
                confirmed = old == change.value
                if not confirmed:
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
                    # Keep this browser open while Muse saves the change (OKF-012).
                    confirmed = await self._reads_back(change)
                if confirmed:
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

    async def _settings_payload(self, page: Page) -> str:
        # The server action id changes on every Muse deploy, so match the
        # response by content rather than by request.
        found: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        limited = False

        async def on_response(resp: Response) -> None:
            nonlocal limited
            # A 429 has no body to match, and another server action can draw one
            # too: it counts only if no usage arrives.
            if _limited_action(resp):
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
