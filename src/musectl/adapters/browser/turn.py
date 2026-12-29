"""Sends one prompt or message, once, and reads what Muse answers."""

from __future__ import annotations

import asyncio
import base64
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import JSHandle, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from musectl.adapters.browser.navigation import (
    _HUNG,
    Navigation,
    _wrong_chat,
)
from musectl.adapters.browser.selectors import (
    _CAPTURE_JS,
    _LIMIT,
    _OPENER,
    _REMOVE,
    _SEND,
    _SEND_READY_JS,
    _TRACK_JS,
    _WORKING_JS,
    COMPOSER,
    FILE_INPUT,
    HISTORY_DONE,
)
from musectl.adapters.session_store import NO_SESSION
from musectl.domain.chat_send import ChatPrompt, ChatReply
from musectl.domain.conversation import (
    ChatChoice,
    ChatTarget,
    ConversationId,
    name_chat,
)
from musectl.domain.links import without_links
from musectl.domain.media import MAX_BYTES, Generated, MediaKind, Turn
from musectl.domain.problem import (
    PROBLEM_BASE,
    MuseProblem,
    ambiguous_result,
    busy,
    capture_failed,
    generation_timeout,
    network,
    no_media,
    not_logged_in,
    page_changed,
    quota_exhausted,
    submit_unconfirmed,
)
from musectl.domain.usage import parse_usage

_BUSY = "Muse is still answering another prompt"
QuotaReader = Callable[[Page], Awaitable[str]]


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
            raise no_media(without_links(text)[:200])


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


class Turns(Navigation):
    """One prompt or message at a time; nothing is ever sent twice."""

    accept_timeout_s: float
    quiet_s: float
    media_quiet_s: float
    reply_quiet_s: float
    capture_timeout_s: float
    view_timeout_s: float
    upload_timeout_s: float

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

    async def _generate(self, turn: Turn, read_quota: QuotaReader) -> Generated:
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
                    await self._check_quota(page, exc, read_quota)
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

    async def _check_quota(
        self, page: Page, exc: MuseProblem, read_quota: QuotaReader
    ) -> None:
        """Read usage once, to tell a used-up quota from another text reply.

        The prompt is sent: a failed read leaves ``exc`` as it is.
        """
        try:
            async with asyncio.timeout(self.load_timeout_s):
                usage = parse_usage(await read_quota(page))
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
        except MemoryError as exc:
            raise capture_failed(f"not enough memory to read the {kind}") from exc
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
        try:
            data = base64.b64decode(b64)
        except MemoryError as exc:
            raise capture_failed(f"not enough memory to read the {kind}") from exc
        if len(data) > MAX_BYTES[kind]:
            raise capture_failed("the decoded media is larger than the allowed limit")
        return data
