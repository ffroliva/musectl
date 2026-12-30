"""A browser error can quote the page's address; the problems raised for it do not."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from musectl.adapters.browser.gateway import PlaywrightGateway
from musectl.adapters.session_store import SessionStore
from musectl.domain.conversation import ChatChoice
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem

PLANTED = "planted-token"
CHAINED = {"locator", "filter", "get_by_role", "or_"}


class BrokenPage:
    """A page, or any locator of it, on which every browser call fails."""

    def __init__(self, error: type[PlaywrightError]) -> None:
        self.error = error
        self.last = self.first = self
        self.url = f"https://muse.ai/thread/x?token={PLANTED}"

    def on(self, *_: object) -> None: ...

    def __getattr__(self, name: str) -> Callable[..., Any]:
        if name in CHAINED:
            return lambda *_, **__: self

        async def fail(*_: object, **__: object) -> None:
            raise self.error(f"{name} failed at {self.url}")

        return fail


Call = Callable[[PlaywrightGateway, Any], Awaitable[object]]
CALLS: dict[str, Call] = {
    "load": lambda gw, page: gw._goto(page),
    "address": lambda gw, page: gw._address(page),
    "history": lambda gw, page: gw._await_history(page, ChatChoice.MAIN),
    "rows": lambda gw, page: gw._message_ids(page),
    "attach": lambda gw, page: gw._attach(page, (Path("a.png"),)),
    "send": lambda gw, page: gw._await_send(page, 0),
    "send with files": lambda gw, page: gw._await_send(page, 1),
    "count": lambda gw, page: gw._count(page, "x"),
    "capture": lambda gw, page: gw._capture(page, MediaKind.AUDIO, []),
    "usage": lambda gw, page: gw._settings_payload(page),
    "sections": lambda gw, page: gw._settings_sections(page),
}


@pytest.mark.parametrize("error", [PlaywrightError, PlaywrightTimeoutError])
@pytest.mark.parametrize("call", CALLS.values(), ids=CALLS)
def test_a_browser_error_never_reaches_the_problem(
    tmp_path: Path, call: Call, error: type[PlaywrightError]
) -> None:
    gw = PlaywrightGateway(SessionStore(tmp_path / "home"))

    async def run() -> None:
        await call(gw, BrokenPage(error))

    coro = run()
    with pytest.raises(MuseProblem) as caught:
        asyncio.run(coro)
    assert caught.value.problem.detail
    assert PLANTED not in repr(caught.value.problem)
    assert PLANTED not in str(caught.value)
