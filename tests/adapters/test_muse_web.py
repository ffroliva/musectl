"""The turn driver against a fake muse.ai page served on 127.0.0.1."""

from __future__ import annotations

import asyncio
import itertools
import json
import re
import socket
import sys
import time
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager, contextmanager, nullcontext, suppress
from pathlib import Path
from typing import Any, cast

import pytest
from playwright.async_api import (
    Browser,
    BrowserContext,
    BrowserType,
    Page,
)
from playwright.async_api import Error as PlaywrightError

from musectl.adapters.browser import navigation, selectors, turn
from musectl.adapters.browser.gateway import PlaywrightGateway
from musectl.adapters.browser.navigation import _first_page
from musectl.adapters.session_store import SESSION_DOMAINS, SessionStore
from musectl.cli import Deps
from musectl.cli import run as run_cli
from musectl.domain.chat_send import ChatPrompt, ChatReply
from musectl.domain.conversation import ChatChoice, ChatTarget, ConversationId
from musectl.domain.links import without_links
from musectl.domain.media import Generated, MediaKind, Turn
from musectl.domain.problem import (
    NO_CHAT_DETAIL,
    MuseProblem,
    NotSent,
    network,
    not_logged_in,
    rate_limited,
)
from tests.adapters.fake_muse import (
    AUTH_COOKIE_NAME,
    AUTH_COOKIE_VALUE,
    DEFAULT_MP3,
    BrowserPool,
    FakeMuse,
    Fast,
    make_usage_body,
    start_fake_muse,
)
from tests.memory_history import MemoryHistory

PROMPT = 'Generate audio:\n--voice "Calming Shawl"\n--text "Hello there."'
MARKDOWN_PROMPT = 'Generate **audio**:\n--voice "Calming_Shawl"\n--text "`Hi` #1."'
LONG_PROMPT = (
    "Generate audio for the opening scene of the documentary we planned:\n"
    '--voice "Calming Shawl"\n--text "Hello there."'
)
HANG_GUARD_S = 60.0  # a hung call fails the test instead of stalling the run


_POOL: BrowserPool | None = None
_POOLED_CLASSES: dict[type[Fast], type[Fast]] = {}


def _pooled_class(cls: type[Fast]) -> type[Fast]:
    pooled = _POOLED_CLASSES.get(cls)
    if pooled is None:

        class _Pooled(cls):  # type: ignore[valid-type,misc]
            _uses_pool = True

            @asynccontextmanager
            async def _page(self) -> AsyncGenerator[Page]:
                assert _POOL is not None
                assert _POOL.browser is not None
                state = cast(Any, self.store.read())
                ctx: BrowserContext | None = None
                try:
                    try:
                        ctx = await _POOL.browser.new_context(storage_state=state)
                    except PlaywrightError as exc:
                        raise not_logged_in.not_sent(
                            "the saved session cannot be read"
                        ) from exc
                    page = await _first_page(ctx)
                    yield page
                finally:
                    if ctx is not None:
                        with suppress(PlaywrightError, TimeoutError):
                            await asyncio.wait_for(ctx.close(), self.load_timeout_s)

        _Pooled.__name__ = f"Pooled{cls.__name__}"
        _POOLED_CLASSES[cls] = pooled = _Pooled
    return pooled


@pytest.fixture(scope="module", autouse=True)
def _browser_pool() -> Iterator[BrowserPool]:
    global _POOL
    pool = BrowserPool()
    try:
        pool.start()
        _POOL = pool
        yield pool
    finally:
        _POOL = None
        pool.stop()


@pytest.fixture(scope="module")
def _server() -> Iterator[FakeMuse]:
    with start_fake_muse() as server:
        yield server


@pytest.fixture
def muse(_server: FakeMuse) -> FakeMuse:
    _server.reset()
    return _server


class RecordingStore(SessionStore):
    """Records save and delete; the session store has its own tests."""

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.saved: list[Any] = []
        self.deleted = False
        self.profile_made = False

    @contextmanager
    def login_profile(self) -> Iterator[Path]:
        self.profile_made = True
        with super().login_profile() as profile:
            yield profile

    def save(self, state: Any) -> None:
        self.saved.append(state)

    def delete(self) -> bool:
        self.deleted = True
        return True


class Short(Fast):
    """For tests that wait out accept, upload, capture or view timeouts."""

    accept_timeout_s = 0.4
    capture_timeout_s = 0.3
    view_timeout_s = 0.3
    upload_timeout_s = 0.4


class ShortLoad(Short):
    """For tests that must wait out load_timeout_s itself."""

    load_timeout_s = 3.0  # a slow page still opens; the product allows 20


@pytest.fixture
def store(tmp_path: Path) -> RecordingStore:
    store = RecordingStore(tmp_path / "home")
    store.home.mkdir()
    store.state_path.write_text('{"cookies": [], "origins": []}', encoding="utf-8")
    return store


def gateway(
    muse: FakeMuse,
    store: SessionStore,
    scenario: str,
    cls: type[Fast] = Fast,
    *,
    pooled: bool = True,
) -> Fast:
    target = _pooled_class(cls) if pooled and _POOL is not None else cls
    return target(store, url=muse.url(scenario))


def generate(
    gw: PlaywrightGateway,
    deadline_s: float = 5.0,
    prompt: str = PROMPT,
    kind: MediaKind = MediaKind.AUDIO,
    files: tuple[Path, ...] = (),
) -> bytes:
    turn = Turn(prompt, kind, deadline_s, files)
    return _run(gw, gw.generate(turn)).data


def generate_in(gw: PlaywrightGateway, chat: ChatTarget) -> Generated:
    return _run(gw, gw.generate(Turn(PROMPT, MediaKind.AUDIO, 5.0, chat=chat)))


def run(call: Any) -> Any:
    return asyncio.run(asyncio.wait_for(call, HANG_GUARD_S))


def _run(gw: PlaywrightGateway, call: Any) -> Any:
    if getattr(gw, "_uses_pool", False) and _POOL is not None:
        return _POOL.run(call, HANG_GUARD_S)
    return run(call)


def problem_of(call: Any) -> Any:
    with pytest.raises(MuseProblem) as exc:
        call()
    problem = exc.value.problem
    assert "http" not in problem.detail
    assert "127.0.0.1" not in problem.detail
    return problem


def slug(problem: Any) -> str:
    return problem.type.rsplit("#", 1)[1]


def dead_url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"http://127.0.0.1:{port}/"


# -- generate: before the prompt is sent


def test_no_session_file_is_not_logged_in_without_a_browser(tmp_path, monkeypatch):
    def no_browser() -> None:
        raise AssertionError("a browser was launched")

    monkeypatch.setattr(navigation, "async_playwright", no_browser)
    gw = PlaywrightGateway(SessionStore(tmp_path / "home"))
    assert slug(problem_of(lambda: generate(gw))) == "not-logged-in"


def test_no_composer_is_not_logged_in(muse, store):
    gw = gateway(muse, store, "nocomposer", ShortLoad)
    problem = problem_of(lambda: generate(gw))
    assert slug(problem) == "not-logged-in"
    assert "changed its page" in problem.detail  # the cause is not known


def test_slow_chat_page_message_names_every_cause(muse, store):
    gw = gateway(muse, store, "nocomposer", ShortLoad)
    problem = problem_of(lambda: generate(gw))
    assert slug(problem) == "not-logged-in"
    assert problem.detail == NO_CHAT_DETAIL
    detail = problem.detail.lower()
    assert "expired" in detail
    assert "slow" in detail
    assert "changed its page" in detail


def test_page_that_fails_before_the_composer_is_not_an_expired_session(muse, store):
    gw = gateway(muse, store, "audio", ClosesWindow)
    for call in (lambda: generate(gw), lambda: _run(gw, gw.check_session())):
        problem = problem_of(call)
        assert slug(problem) == "browser-unavailable"
        assert "closed" not in problem.detail
    assert muse.submissions == 0


def test_page_that_cannot_open_is_browser_unavailable(muse, store, monkeypatch):
    # Spawns a persistent Chromium context for login(); cold start can exceed 1.5 s.
    async def fail(self: Any) -> None:
        raise PlaywrightError("Target crashed at C:/secret/chrome.exe")

    monkeypatch.setattr(BrowserContext, "new_page", fail)
    monkeypatch.setattr(BrowserContext, "pages", property(lambda self: []))
    gw = gateway(muse, store, "audio")
    for call in (lambda: generate(gw), lambda: run(gw.login(timeout_s=1))):
        problem = problem_of(call)
        assert slug(problem) == "browser-unavailable"
        assert "secret" not in problem.detail
        assert "crashed" not in problem.detail
    assert muse.submissions == 0
    assert store.saved == []


def test_hung_page_before_the_prompt_is_page_changed_and_nothing_sent(
    muse, store, monkeypatch
):
    async def never(self: Any, *args: Any, **kwargs: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(Page, "evaluate", never)
    problem = problem_of(lambda: generate(gateway(muse, store, "audio", ShortLoad)))
    assert slug(problem) == "page-changed"
    assert "nothing was sent" in problem.detail
    assert muse.submissions == 0


def test_unreachable_page_is_network(store):
    gw = _pooled_class(Fast)(store, url=dead_url())
    assert slug(problem_of(lambda: generate(gw))) == "network"


def test_history_never_complete_is_page_changed(muse, store):
    gw = gateway(muse, store, "nohistory", ShortLoad)
    assert slug(problem_of(lambda: generate(gw))) == "page-changed"
    assert muse.submissions == 0


def test_browser_that_cannot_start_is_browser_unavailable(muse, store, monkeypatch):
    # Starts the Playwright driver twice (unpooled generate + login); ~1.7 s on Windows.
    sandboxed = []

    async def fail(*args: Any, **kwargs: Any) -> None:
        sandboxed.append(kwargs["chromium_sandbox"])
        raise PlaywrightError("Executable doesn't exist at C:/secret/chrome.exe")

    monkeypatch.setattr(BrowserType, "launch", fail)
    monkeypatch.setattr(BrowserType, "launch_persistent_context", fail)
    gw = gateway(muse, store, "audio", pooled=False)
    for call in (lambda: generate(gw), lambda: run(gw.login(timeout_s=1))):
        problem = problem_of(call)
        assert slug(problem) == "browser-unavailable"
        assert "secret" not in problem.detail
        assert "chrome" not in problem.detail
    assert muse.submissions == 0
    # Both browsers show web pages next to the session, so both ask for the sandbox.
    assert sandboxed == [sys.platform != "linux"] * 2


@pytest.mark.parametrize("content", ["not json", '{"cookies": 5}'])
def test_unreadable_session_is_not_logged_in(muse, store, content):
    store.state_path.write_text(content, encoding="utf-8")
    problem = problem_of(lambda: generate(gateway(muse, store, "audio", pooled=False)))
    assert slug(problem) == "not-logged-in"
    assert problem.detail == "the saved session cannot be read"


def test_browser_page_receives_saved_state_as_dict_with_cookies(
    muse, tmp_path, monkeypatch
):
    store = SessionStore(tmp_path / "home")
    store.save(
        {
            "cookies": [
                {
                    "name": "muse_saved",
                    "value": "invented-browser-cookie",
                    "domain": "127.0.0.1",
                    "path": "/",
                    "expires": -1,
                    "httpOnly": False,
                    "secure": False,
                    "sameSite": "Lax",
                }
            ],
            "origins": [],
        }
    )
    seen: list[object] = []
    real_new_context = Browser.new_context

    async def spy_new_context(
        self: Browser, *args: Any, **kwargs: Any
    ) -> BrowserContext:
        seen.append(kwargs.get("storage_state"))
        return await real_new_context(self, *args, **kwargs)

    monkeypatch.setattr(Browser, "new_context", spy_new_context)
    gw = gateway(muse, store, "e2e-audio", pooled=False)

    async def read_cookies() -> list[dict[str, Any]]:
        async with gw._page() as page:
            await page.goto(muse.url("e2e-audio"), wait_until="load")
            return cast(list[dict[str, Any]], await page.context.cookies())

    cookies = run(read_cookies())

    assert len(seen) == 1
    assert isinstance(seen[0], dict)
    assert list(store.home.glob("session-*.tmp")) == []
    assert any(
        c["name"] == "muse_saved" and c["value"] == "invented-browser-cookie"
        for c in cookies
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_damaged_protected_session_fails_not_sent_without_submitting(muse, tmp_path):
    store = SessionStore(tmp_path / "home")
    store.save(
        {
            "cookies": [
                {
                    "name": "muse_saved",
                    "value": "invented-damaged-secret",
                    "domain": "127.0.0.1",
                    "path": "/",
                }
            ],
            "origins": [],
        }
    )
    raw = store.state_path.read_bytes()
    damaged = raw[:-1] + bytes([raw[-1] ^ 0xFF])
    store.state_path.write_bytes(damaged)

    gw = gateway(muse, store, "audio", pooled=False)
    with pytest.raises(NotSent) as exc:
        generate(gw)

    problem = exc.value.problem
    body = json.dumps(problem.to_dict())
    assert slug(problem) == "not-logged-in"
    assert problem.detail == "the saved session cannot be read"
    assert "auth login" in problem.remediation
    assert "invented-damaged-secret" not in body
    assert str(tmp_path) not in body
    assert muse.submissions == 0
    assert store.state_path.read_bytes() == damaged


def test_composer_that_cannot_be_filled_is_page_changed(muse, store):
    problem = problem_of(lambda: generate(gateway(muse, store, "nofill", ShortLoad)))
    assert slug(problem) == "page-changed"
    assert "message box" in problem.detail
    assert muse.submissions == 0


@pytest.mark.parametrize("locale", ["es", "ja", "translated_send"])
def test_localized_audio_submits_once(muse, store, locale):
    gw = gateway(muse, store, f"e2e-audio&{locale}")
    assert generate(gw) == DEFAULT_MP3
    assert muse.submissions == 1


@pytest.mark.parametrize("scenario", ["missing-send", "duplicate-send"])
def test_unrecognized_composer_never_submits(muse, store, scenario):
    problem = problem_of(lambda: generate(gateway(muse, store, scenario, ShortLoad), 1))
    assert slug(problem) == "page-changed"
    assert muse.submissions == 0


def test_translated_play_control_uses_the_audio_slider(muse, store):
    assert generate(gateway(muse, store, "e2e-audio&translated_play")) == DEFAULT_MP3
    assert muse.submissions == 1


def test_media_controls_match_redacted_captures_without_labels(muse, store):
    gw = gateway(muse, store, "audio")

    async def check() -> None:
        async with gw._page() as page:
            markup = "".join(
                Path(__file__).with_name(name).read_text(encoding="utf-8")
                for name in ("muse_turn_capture.html", "musectl_capture.html")
            )
            await page.set_content(
                re.sub(r' (?:aria-label|placeholder)="[^"]*"', "", markup)
            )
            prompt = await page.locator('[data-message-role="user"] p').text_content()
            tracker = await page.evaluate_handle(
                selectors._TRACK_JS,
                [[], prompt, "audio", selectors._OPENER[MediaKind.AUDIO]],
            )
            snap = await tracker.evaluate("t => t.snapshot()")
            assert snap["ready"]
            await page.locator('[data-message-role="user"] p').evaluate(
                r"p => p.textContent = p.textContent.replaceAll('\n', '\r\n')"
            )
            assert (await tracker.evaluate("t => t.snapshot()"))["ready"]
            await page.locator('[data-message-role="user"] p').evaluate(
                "p => p.textContent += ' more'"
            )
            assert (await tracker.evaluate("t => t.snapshot()"))["conflict"]
            assert await page.locator(selectors.COMPOSER).count() == 1
            for kind, opener in selectors._OPENER.items():
                card = page.get_by_test_id(
                    f"hatch-chat-attachment-presentation-{kind.value}"
                )
                assert await card.locator(opener).count() == 1
            viewers = page.locator(selectors.VIEWER)
            assert await viewers.count() == 2
            assert await viewers.locator(selectors._CLOSE).count() == 2

    _run(gw, check())


@pytest.mark.parametrize(
    "scenario", ["busy", "busytask", "busy&es", "busytask&ja", "busy-on-input&es"]
)
def test_muse_still_working_is_busy_and_nothing_is_sent(muse, store, scenario):
    gw = gateway(muse, store, scenario)
    assert slug(problem_of(lambda: generate(gw))) == "busy"
    assert muse.submissions == 0


# -- generate: after the prompt is sent


# -- generate: which chat


def test_main_chat_is_the_home_page_and_reports_no_side_chat(muse, store):
    assert generate_in(gateway(muse, store, "audio"), ChatChoice.MAIN) == Generated(
        b"ID3-ours"
    )
    assert muse.pages == ["/"]


def test_named_side_chat_is_opened_by_its_id(muse, store):
    result = generate_in(gateway(muse, store, "audio"), ConversationId("side-0"))
    assert result == Generated(b"ID3-ours", ConversationId("side-0"))
    assert muse.pages == ["/thread/side-0"]
    assert muse.submissions == 1


def test_new_side_chat_reports_the_id_the_page_gives_it(muse, store):
    result = generate_in(gateway(muse, store, "audio"), ChatChoice.NEW)
    assert result == Generated(b"ID3-ours", ConversationId("side-1"))
    assert muse.pages == ["/thread/new"]


def test_a_new_chat_redrawn_while_muse_answers_still_returns_the_media(muse, store):
    result = generate_in(gateway(muse, store, "redraw"), ChatChoice.NEW)
    assert result == Generated(b"ID3-ours", ConversationId("side-1"))
    assert muse.submissions == 1


class ShortAbsence(Short):
    """Longer than the fake takes to show the final row, shorter than the deadline."""

    accept_timeout_s = 2.0


@pytest.mark.parametrize(
    ("scenario", "cls", "deadline_s"),
    [
        ("vanish", ShortAbsence, 10.0),  # away longer than the limit
        ("vanish", Fast, 2.5),  # still away at the deadline
        ("reid", Fast, 10.0),  # back under another id
    ],
)
def test_a_prompt_row_that_is_not_back_as_itself_is_ambiguous(
    muse, store, scenario, cls, deadline_s
):
    gw = gateway(muse, store, scenario, cls)
    problem = problem_of(lambda: generate(gw, deadline_s))
    assert slug(problem) == "ambiguous-result"
    assert muse.submissions == 1


def test_a_redrawn_row_still_busy_at_the_deadline_keeps_the_result(muse, store):
    assert generate(gateway(muse, store, "busyredraw"), 3.0) == b"ID3-ours"


def test_time_the_row_is_away_is_not_quiet_time():
    watch = turn._Watch(deadline_s=100.0, accept_s=30.0, quiet_s=10.0)
    watch.begin(0.0)
    reply: dict[str, Any] = {
        "accepted": True,
        "idle": True,
        "card": False,
        "ready": False,
    }
    reply["text"] = "Soon."
    assert not watch.ready(reply, 1.0)
    assert not watch.ready({"gone": True}, 2.0)
    assert not watch.ready(reply, 20.0)


def test_new_side_chat_without_an_id_in_the_address_still_returns_the_media(
    muse, store
):
    result = generate_in(gateway(muse, store, "audio&newid=none"), ChatChoice.NEW)
    assert result == Generated(b"ID3-ours", None)


def test_unknown_chat_that_falls_back_to_main_is_refused_before_sending(muse, store):
    problem = problem_of(
        lambda: generate_in(gateway(muse, store, "audio"), ConversationId("missing"))
    )
    assert slug(problem) == "not-found"
    assert "missing" in problem.detail
    assert muse.submissions == 0


def test_signed_out_side_chat_is_not_logged_in_rather_than_a_wrong_id(muse, store):
    # As measured: signed out, /thread/<id> goes to the public page at "/".
    problem = problem_of(
        lambda: generate_in(
            gateway(muse, store, "auth_session", ShortLoad), ConversationId("side-0")
        )
    )
    assert slug(problem) == "not-logged-in"
    assert muse.submissions == 0


def test_side_chat_whose_history_is_slow_is_not_called_a_wrong_id(muse, store):
    # The chat is there and keeps its message box; its history outlasts the wait.
    problem = problem_of(
        lambda: generate_in(
            gateway(muse, store, "audio", ShortLoad), ConversationId("slow")
        )
    )
    assert slug(problem) == "page-changed"
    assert muse.submissions == 0


def test_id_not_in_muse_format_is_not_found_rather_than_signed_out(muse, store):
    # As measured: such an id keeps its address, and the message box goes away.
    for gw in (
        gateway(muse, store, "audio", ShortLoad),
        gateway(muse, store, "audio&gone=0", ShortLoad),
        gateway(muse, store, "audio&hide=1&gone=300", ShortLoad),
    ):
        problem = problem_of(lambda gw=gw: generate_in(gw, ConversationId("typo")))
        assert slug(problem) == "not-found"
    assert muse.submissions == 0


def test_failure_after_sending_names_the_side_chat(muse, store):
    for chat, named in (
        (ChatChoice.NEW, "side-1"),
        (ConversationId("side-0"), "side-0"),
    ):
        problem = problem_of(
            lambda chat=chat: generate_in(gateway(muse, store, "textonly"), chat)
        )
        assert slug(problem) == "no-media"
        assert problem.detail.endswith(f"; the prompt went to side chat {named}")


def test_chat_that_moves_away_before_enter_is_refused(muse, store):
    # The address changes after the history loads, while the prompt is typed.
    problem = problem_of(
        lambda: generate_in(
            gateway(muse, store, "audio&late=1"), ConversationId("side-0")
        )
    )
    assert slug(problem) == "not-found"
    assert muse.submissions == 0


def test_returns_our_card_once_the_turn_is_done(muse, store):
    # Our row changes id twice and is busy at first; an old card is in history.
    # Play loads nothing until "Stop task" goes, so an early capture fails.
    assert generate(gateway(muse, store, "audio")) == b"ID3-ours"
    assert muse.submissions == 1


def test_waits_for_a_busy_card_without_any_stop_button(muse, store):
    assert generate(gateway(muse, store, "cardbusy")) == b"ID3-ours"


@pytest.mark.parametrize(
    "prompt,other",
    [
        ("balance +40", "balance -40"),
        ("C#", "C"),
        ("Case", "case"),
        ("a  b", "a b"),
        ("Hi 🐈", "Hi 🐕"),
        ("?!", "!!"),
    ],
)
def test_distinct_bodies_never_match(muse, store, prompt, other):
    from urllib.parse import quote

    gw = gateway(muse, store, "different-body&body=" + quote(other), Short)
    problem = problem_of(lambda: generate(gw, prompt=prompt))
    assert slug(problem) == "submit-unconfirmed"


@pytest.mark.parametrize("prompt", ["?!", "You: C# 🐈", "a  b", "a\r\nb"])
def test_exact_body_without_label(muse, store, prompt):
    assert (
        generate(gateway(muse, store, "e2e-audio&bare"), prompt=prompt) == DEFAULT_MP3
    )


@pytest.mark.parametrize("kind", list(MediaKind))
@pytest.mark.parametrize(
    "conflict",
    ["duplicate", "transient", "row", "card", "source", "late-source", "failed-read"],
)
def test_conflict_during_capture_discards_bytes(muse, store, kind, conflict):
    gw = gateway(muse, store, f"e2e-{kind.value}&conflict={conflict}")
    problem = problem_of(lambda: generate(gw, kind=kind))
    assert slug(problem) == "ambiguous-result"
    assert problem.retryable is False
    assert muse.submissions == 1


@pytest.mark.parametrize(
    ("scenario", "kind"),
    [
        ("e2e-image&conflict=loading-thumbnail", MediaKind.IMAGE),
        ("deadcard&playing", MediaKind.AUDIO),
        ("e2e-video&stale", MediaKind.VIDEO),
        ("e2e-audio&conflict=stalled-read", MediaKind.AUDIO),
    ],
)
def test_conflict_precedes_capture_timeout(muse, store, scenario, kind):
    gw = gateway(muse, store, scenario, Short)
    assert slug(problem_of(lambda: generate(gw, 1, kind=kind))) == "ambiguous-result"


def test_viewer_preview_is_not_the_result(muse, store):
    gw = gateway(muse, store, "image&preview")
    assert b"ours" in generate(gw, kind=MediaKind.IMAGE)
    assert muse.submissions == 1


def test_provisional_foreign_row_is_a_turn_boundary(muse, store):
    gw = gateway(muse, store, "missing-id")
    assert slug(problem_of(lambda: generate(gw, 0.6))) == "generation-timeout"


def test_audio_replaced_before_first_poll_is_ambiguous(muse, store):
    gw = gateway(muse, store, "e2e-audio&conflict=swap")
    assert slug(problem_of(lambda: generate(gw))) == "ambiguous-result"


@pytest.mark.parametrize("scenario", ["full-long", "expand"])
def test_long_prompt_is_matched_when_shown_in_full(muse, store, scenario):
    prompt = LONG_PROMPT + " more detail" * 100
    assert len(prompt) > 766
    gw = gateway(muse, store, scenario)
    assert generate(gw, prompt=prompt) == b"ID3-ours"


def test_shortened_foreign_prefix_is_not_taken_for_a_prompt_of_766(muse, store):
    prompt = "Generate audio:\n" + "x" * (766 - len("Generate audio:\n"))
    problem = problem_of(
        lambda: generate(gateway(muse, store, "other-prefix", Short), prompt=prompt)
    )
    assert slug(problem) == "submit-unconfirmed"
    assert store.saved == []
    assert muse.submissions == 1


@pytest.mark.parametrize(
    "scenario",
    [
        "longer",
        "prefixed",
        "identical",
        "split-body",
        "extra-block",
        "line-break",
        "unknown-label",
    ],
)
def test_ambiguous_prompt_is_not_taken(muse, store, scenario):
    problem = problem_of(lambda: generate(gateway(muse, store, scenario, Short)))
    assert slug(problem) == "submit-unconfirmed"
    assert muse.submissions == 1


def test_lone_different_cut_row_is_not_taken(muse, store):
    prompt = "Generate audio:\n" + "x" * (767 - len("Generate audio:\n"))
    problem = problem_of(
        lambda: generate(gateway(muse, store, "lone-different", Short), prompt=prompt)
    )
    assert slug(problem) == "submit-unconfirmed"
    assert store.saved == []
    assert muse.submissions == 1


def test_boundary_counts_unicode_code_points(muse, store):
    prompt = "Generate audio:\n" + "𐐀" * (766 - len("Generate audio:\n"))
    assert len(prompt) == 766
    problem = problem_of(
        lambda: generate(gateway(muse, store, "other-prefix", Short), prompt=prompt)
    )
    assert slug(problem) == "submit-unconfirmed"
    assert store.saved == []
    assert muse.submissions == 1


def test_other_clients_shortened_copy_not_taken(muse, store):
    prompt = "Generate audio for this scene: " + ("a detailed description " * 45)
    problem = problem_of(
        lambda: generate(gateway(muse, store, "other-shortened", Short), prompt=prompt)
    )
    assert slug(problem) == "submit-unconfirmed"


def test_older_identical_prompt_is_not_taken(muse, store):
    assert generate(gateway(muse, store, "older-identical")) == b"ID3-ours"


def test_another_runs_row_with_the_same_first_line_is_not_ours(muse, store):
    assert generate(gateway(muse, store, "other")) == b"ID3-ours"


def test_markdown_prompt_must_retain_literal_characters(muse, store):
    assert (
        generate(gateway(muse, store, "e2e-audio"), prompt=MARKDOWN_PROMPT)
        == DEFAULT_MP3
    )


def test_lossy_markdown_cannot_confirm_the_prompt(muse, store):
    gw = gateway(muse, store, "markdown", Short)
    problem = problem_of(lambda: generate(gw, prompt=MARKDOWN_PROMPT))
    assert slug(problem) == "submit-unconfirmed"
    assert problem.retryable is False
    assert muse.submissions == 1


def test_our_row_that_stays_busy_is_submit_unconfirmed(muse, store):
    problem = problem_of(lambda: generate(gateway(muse, store, "minebusy", Short)))
    assert slug(problem) == "submit-unconfirmed"


def test_history_rerendered_with_new_ids_never_returns_old_media(muse, store):
    problem = problem_of(lambda: generate(gateway(muse, store, "rerender", Short)))
    assert slug(problem) == "submit-unconfirmed"
    assert problem.retryable is False


def test_first_prompt_on_an_empty_history_returns_our_card(muse, store):
    assert generate(gateway(muse, store, "fresh")) == b"ID3-ours"


def test_a_row_added_while_files_upload_is_never_ours(muse, store, tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(b"\x89PNG")
    gw = gateway(muse, store, "foreign", Short)
    problem = problem_of(lambda: generate(gw, files=(f,)))
    assert slug(problem) == "submit-unconfirmed"


def test_old_card_rendered_late_is_never_returned(muse, store):
    assert generate(gateway(muse, store, "late")) == b"ID3-ours"


def test_same_prompt_rendered_above_history_is_not_our_row(muse, store):
    problem = problem_of(lambda: generate(gateway(muse, store, "dup", Short)))
    assert slug(problem) == "submit-unconfirmed"
    assert problem.retryable is False
    assert muse.submissions == 1


def test_text_reply_is_no_media_and_a_later_turn_card_is_not_ours(muse, store):
    problem = problem_of(lambda: generate(gateway(muse, store, "textonly")))
    assert slug(problem) == "no-media"
    assert problem.detail.startswith("Sorry, I can't make audio now.")
    reply, status = problem.detail.split("; quota status: ")
    assert (len(reply), status) == (200, "SUFFICIENT")
    for link in ("example", "muse.ai"):
        assert link not in problem.detail


def test_still_working_at_the_deadline_is_generation_timeout(muse, store):
    problem = problem_of(lambda: generate(gateway(muse, store, "slow"), 0.5))
    assert slug(problem) == "generation-timeout"


def test_our_card_at_the_deadline_is_captured(muse, store):
    # "Stop task" never goes away, but our card is there.
    assert generate(gateway(muse, store, "lingering"), 0.5) == b"ID3-ours"


def test_card_that_loads_nothing_is_capture_failed(muse, store):
    problem = problem_of(lambda: generate(gateway(muse, store, "deadcard", Short)))
    assert slug(problem) == "capture-failed"


def test_rejected_blob_fetch_is_capture_failed(muse, store):
    problem = problem_of(lambda: generate(gateway(muse, store, "revoked", Short)))
    assert slug(problem) == "capture-failed"


@pytest.mark.parametrize("scenario", ["video-data", "video-cross"])
def test_capture_refuses_foreign_source(muse, store, scenario):
    gw = gateway(muse, store, scenario, Short)
    problem = problem_of(lambda: generate(gw, kind=MediaKind.VIDEO))
    assert slug(problem) == "capture-failed"
    assert "source was refused" in problem.detail


def test_capture_refuses_oversized_blob(muse, store, monkeypatch):
    monkeypatch.setitem(turn.MAX_BYTES, MediaKind.VIDEO, 1024)
    gw = gateway(muse, store, "video-big", Short)
    problem = problem_of(lambda: generate(gw, kind=MediaKind.VIDEO))
    assert slug(problem) == "capture-failed"
    # refused by the page on blob.size, not by the check on the decoded bytes
    assert "the media is larger than" in problem.detail


def test_decoded_length_over_cap_refused(muse, store, monkeypatch):
    monkeypatch.setitem(turn.MAX_BYTES, MediaKind.AUDIO, 1024)
    gw = gateway(muse, store, "deadcard", Short)

    class Page:
        async def evaluate(self, script: str, args: list[Any]) -> str:
            return "A" * 2732  # decodes to 2049 bytes

    problem = problem_of(
        lambda: run(gw._capture(cast(Any, Page()), MediaKind.AUDIO, []))
    )
    assert slug(problem) == "capture-failed"
    assert "decoded media is larger" in problem.detail


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("hang", "submit-unconfirmed"),
        ("hangafter", "generation-timeout"),
        ("hangplay", "capture-failed"),
    ],
)
def test_hung_page_is_bounded_by_the_phase_reached(muse, store, scenario, expected):
    problem = problem_of(lambda: generate(gateway(muse, store, scenario, Short), 0.5))
    assert slug(problem) == expected
    assert problem.retryable is False


class PatientAccept(Fast):
    accept_timeout_s = 2 * HANG_GUARD_S
    capture_timeout_s = 0.3


def test_deadline_shorter_than_the_acceptance_wait_bounds_it(muse, store):
    # Waiting out the acceptance time would trip the hang guard.
    gw = gateway(muse, store, "dup", PatientAccept)
    assert slug(problem_of(lambda: generate(gw, 0.3))) == "submit-unconfirmed"


def test_browser_close_that_hangs_does_not_hold_the_problem(muse, store, monkeypatch):
    # Unpooled Chromium launch + two load_timeout_s waits (nocomposer + hung close).
    async def never(self: Any, **kwargs: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(Browser, "close", never)
    gw = gateway(muse, store, "nocomposer", ShortLoad, pooled=False)
    problem = problem_of(lambda: generate(gw))
    assert slug(problem) == "not-logged-in"


def test_browser_error_after_enter_is_submit_unconfirmed_and_sent_once(muse, store):
    muse.submit_delay_s = 0.3  # a late count would read 0
    problem = problem_of(lambda: generate(gateway(muse, store, "crash")))
    assert slug(problem) == "submit-unconfirmed"
    assert "page broke" not in problem.detail
    assert muse.submissions == 1


# -- image and video


@pytest.mark.parametrize("scenario", ["image", "image&es", "image&lazy"])
def test_files_are_attached_before_the_prompt_and_our_full_image_returned(
    muse, store, tmp_path, scenario
):
    # An old image with the same alt is in history and in the viewer's gallery;
    # our card is lazy and below the fold.
    files = (tmp_path / "a.png", tmp_path / "b.png")
    for f in files:
        f.write_bytes(b"\x89PNG")
    data = generate(gateway(muse, store, scenario), kind=MediaKind.IMAGE, files=files)
    assert b'width="1152"' in data
    assert b"<!--ours-->" in data
    assert (muse.submissions, muse.files) == (1, 2)


def test_slow_upload_is_waited_out_and_the_turn_carries_the_files(
    muse, store, tmp_path
):
    # Remove buttons show at once; Send stays aria-disabled for 1.5 s, plus 0.4 s
    # media completion and 0.1 s history load in fake_muse.html (> 2 s floor).
    files = (tmp_path / "a.png", tmp_path / "b.png")
    for f in files:
        f.write_bytes(b"\x89PNG")
    data = generate(
        gateway(muse, store, "slowupload"), kind=MediaKind.IMAGE, files=files
    )
    assert b"<!--ours-->" in data
    assert (muse.submissions, muse.files) == (1, 2)


def test_upload_that_never_ends_is_a_retryable_network_problem(muse, store, tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(b"\x89PNG")
    gw = gateway(muse, store, "stuckupload", Short)
    problem = problem_of(lambda: generate(gw, kind=MediaKind.IMAGE, files=(f,)))
    assert slug(problem) == "network"
    assert problem.retryable is True
    assert problem.detail == "the attachments did not finish uploading"
    assert muse.submissions == 0


def test_a_missing_send_button_is_page_changed_not_network(muse, store, tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(b"\x89PNG")
    gw = gateway(muse, store, "nosend", Short)
    problem = problem_of(lambda: generate(gw, kind=MediaKind.IMAGE, files=(f,)))
    assert slug(problem) == "page-changed"
    assert muse.submissions == 0


def test_upload_dropped_before_enter_is_page_changed_and_nothing_sent(
    muse, store, tmp_path
):
    files = (tmp_path / "a.png", tmp_path / "b.png")
    for f in files:
        f.write_bytes(b"\x89PNG")
    gw = gateway(muse, store, "dropupload")
    problem = problem_of(lambda: generate(gw, kind=MediaKind.IMAGE, files=files))
    assert slug(problem) == "page-changed"
    assert muse.submissions == 0


def test_media_text_reply_is_not_final_after_the_audio_quiet_time(muse, store):
    # Text at once and nothing busy; fake_muse.html renders the card after 1.0 s
    # (> quiet_s) plus 0.1 s history load and viewer capture (~1.5 s floor).
    data = generate(gateway(muse, store, "textfirst"), kind=MediaKind.IMAGE)
    assert b"<!--ours-->" in data


class ViewerSpy(Fast):
    """Counts the viewers left open once a capture ends."""

    left: int = -1

    async def _capture(self, page: Any, kind: MediaKind, args: list[Any]) -> bytes:
        try:
            return await super()._capture(page, kind, args)
        finally:
            self.left = await page.locator("[data-hatch-media-lightbox]").count()


class ShortViewerSpy(ViewerSpy):
    """``ViewerSpy`` for tests where the viewer wait is expected to expire."""

    view_timeout_s = Short.view_timeout_s


@pytest.mark.parametrize("scenario", ["image", "image&ja"])
def test_viewer_is_found_by_its_mark_and_closed_after_a_capture(muse, store, scenario):
    # An unrelated dialog with a wide image and a Close button comes first.
    gw = gateway(muse, store, scenario, ViewerSpy)
    assert isinstance(gw, ViewerSpy)
    assert b"<!--ours-->" in generate(gw, 1.0, kind=MediaKind.IMAGE)
    assert gw.left == 0


def test_viewer_without_the_full_image_is_closed_and_capture_failed(muse, store):
    gw = gateway(muse, store, "nofull", ShortViewerSpy)
    assert isinstance(gw, ViewerSpy)
    problem = problem_of(lambda: generate(gw, 1.0, kind=MediaKind.IMAGE))
    assert slug(problem) == "capture-failed"
    assert gw.left == 0


def test_attachment_never_ready_is_page_changed_and_nothing_sent(muse, store, tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(b"\x89PNG")
    gw = gateway(muse, store, "noattach", ShortLoad)
    problem = problem_of(lambda: generate(gw, kind=MediaKind.IMAGE, files=(f,)))
    assert slug(problem) == "page-changed"
    assert muse.submissions == 0


@pytest.mark.parametrize("scenario", ["video", "video&ja"])
def test_video_waits_out_its_placeholder_and_returns_the_viewer_video(
    muse, store, scenario
):
    # An old video card is in history and another player is outside the viewer.
    data = generate(gateway(muse, store, scenario), kind=MediaKind.VIDEO)
    assert data == b"ftyp-ours"
    assert muse.submissions == 1


@pytest.mark.parametrize(
    ("scenario", "kind"),
    [
        ("noviewer", MediaKind.IMAGE),
        ("videonoviewer", MediaKind.VIDEO),
        ("videostuck", MediaKind.VIDEO),
    ],
)
def test_result_that_cannot_be_viewed_is_capture_failed(muse, store, scenario, kind):
    # Video scenarios wait 0.1 s history + 0.7 s placeholder + 0.3 s view timeout (~1.5 s).
    problem = problem_of(
        lambda: generate(gateway(muse, store, scenario, Short), 1.0, kind=kind)
    )
    assert slug(problem) == "capture-failed"
    assert problem.retryable is False


# -- links in a reply

# What the link pattern replaces, pinned before it was made linear.
LINKS = [
    ("see:https://x", "[link]"),
    ("a://b://c", "[link]"),
    ("://x", "://x"),
    ("a://", "a://"),
    ("a.b", "a.b"),
    ("a.b.c", "a.b.c"),
    ("a.b/c", "[link]"),
    ("x.y.z/", "[link]"),
    ("www.x", "[link]"),
    ("www.", "www."),
    ("(www.x.com).", "([link]"),
    ("-foo.com/x", "-[link]"),
    ("a-www.x", "a-[link]"),
    ("x_y.!foo.com/z", "x_y.![link]"),
    ("muse.ai/settings.", "[link]"),
    ("Visit https://x.example/help, now", "Visit [link] now"),
    ("e.g. this/that", "e.g. this/that"),
    ("plain words, no link.", "plain words, no link."),
]


@pytest.mark.parametrize(("text", "expected"), LINKS)
def test_links_in_a_reply_are_replaced(text, expected):
    assert without_links(text) == expected


# The pattern links were replaced with before it was made linear.
OLD_LINK = re.compile(r"\S+://\S+|\bwww\.\S+|\b[\w-]+(?:\.[\w-]+)+/\S*")


def test_links_are_replaced_as_the_old_pattern_did_on_every_short_text():
    for n in range(1, 6):
        for chars in itertools.product("aw.-/: ", repeat=n):
            text = "".join(chars)
            assert without_links(text) == OLD_LINK.sub("[link]", text), text


def test_link_pattern_is_fast_on_a_long_run_without_a_link():
    start = time.perf_counter()
    for run in ("a-" * 5_000, "a:" * 5_000, "a." * 5_000):
        assert without_links(run) == run
    assert time.perf_counter() - start < 1.0


# -- session

# Only bounds a hang: a sign-in that works ends as soon as Muse confirms it.
SIGN_IN_S = 30


def test_check_session_without_file_is_not_logged_in_without_a_browser(
    tmp_path, monkeypatch, capsys
):
    def no_browser() -> None:
        raise AssertionError("a browser was launched")

    monkeypatch.setattr(navigation, "async_playwright", no_browser)
    gw = PlaywrightGateway(SessionStore(tmp_path / "home"))
    problem = problem_of(lambda: asyncio.run(gw.check_session()))
    assert slug(problem) == "not-logged-in"
    assert problem.detail == "no saved Muse session"

    assert (
        run_cli(["auth", "status", "--json"], Deps(gw, nullcontext, MemoryHistory()))
        == 3
    )
    body = json.loads(capsys.readouterr().out)
    assert body["error"]["type"].endswith("#not-logged-in")
    assert body["error"]["detail"] == "no saved Muse session"


def test_check_session_true_with_composer(muse, store):
    # Exercises unpooled PlaywrightGateway._page() launch/close; cold Chromium start ~1.5 s.
    gw = gateway(muse, store, "auth_login", pooled=False)
    assert _run(gw, gw.check_session()) is True


def test_check_session_false_without_composer(muse, store):
    gw = gateway(muse, store, "nocomposer", ShortLoad)
    assert _run(gw, gw.check_session()) is False


def test_check_session_unreachable_is_network(store):
    gw = _pooled_class(Fast)(store, url=dead_url())
    assert slug(problem_of(lambda: _run(gw, gw.check_session()))) == "network"


def test_logout_deletes_the_store(store):
    assert asyncio.run(PlaywrightGateway(store).logout()) is True
    assert store.deleted


@pytest.mark.parametrize("scenario", ["auth_api", "auth_login"])
def test_login_validates_cookies_with_or_without_composer(muse, tmp_path, scenario):
    # login() launches a persistent Chromium context on disk (~1.6 s cold start).
    store = RecordingStore(tmp_path / "fresh")
    kept, dropped = asyncio.run(
        gateway(muse, store, scenario).login(timeout_s=SIGN_IN_S)
    )
    assert store.profile_made
    assert muse.login_checks == [True]
    assert len(store.saved) == 1
    assert "cookies" in store.saved[0]
    assert kept == ["127.0.0.1"]
    assert dropped == []


class MuseOnly(Fast):
    session_domains = SESSION_DOMAINS


MUSE_ORIGIN = {
    "origin": "https://muse.ai",
    "localStorage": [{"name": "k", "value": "v"}],
}


async def state_with_muse_origin(self: Any, **kwargs: Any) -> Any:
    """The local page has no muse.ai data; add origin storage of muse.ai only."""
    state = await REAL_STORAGE_STATE(self, **kwargs)
    return {**state, "origins": [*state.get("origins", []), MUSE_ORIGIN]}


REAL_STORAGE_STATE = BrowserContext.storage_state


def test_login_saves_only_the_session_domains(muse, tmp_path, monkeypatch):
    monkeypatch.setattr(BrowserContext, "storage_state", state_with_muse_origin)
    store = RecordingStore(tmp_path / "fresh")
    kept, dropped = asyncio.run(
        gateway(muse, store, "auth_login", MuseOnly).login(timeout_s=SIGN_IN_S)
    )
    assert PlaywrightGateway.session_domains == SESSION_DOMAINS
    assert (kept, dropped) == ([], ["127.0.0.1"])
    assert store.saved[0]["cookies"] == []
    assert store.saved[0]["origins"] == [MUSE_ORIGIN]  # origin storage alone counts


class OtherSiteOnly(Fast):
    session_domains = ("example.org",)


def test_login_that_keeps_nothing_saves_nothing(muse, tmp_path):
    store = SessionStore(tmp_path / "home")
    store.save({"cookies": [{"name": "earlier", "domain": "example.org"}]})
    earlier = store.state_path.read_bytes()
    gw = gateway(muse, store, "auth_login", OtherSiteOnly)

    problem = problem_of(lambda: run(gw.login(timeout_s=SIGN_IN_S)))

    assert slug(problem) == "not-logged-in"
    assert "example.org" in problem.detail
    assert AUTH_COOKIE_NAME not in problem.detail
    assert AUTH_COOKIE_VALUE not in problem.detail
    assert store.state_path.read_bytes() == earlier
    assert list(store.home.glob("profile-*")) == []


def test_login_profile_is_removed_after_the_browser_closes(muse, tmp_path):
    store = RecordingStore(tmp_path / "fresh")
    asyncio.run(
        gateway(muse, store, "auth_login").login(timeout_s=SIGN_IN_S)
    )  # sets a cookie
    assert list(store.home.glob("profile*")) == []


def test_login_waits_for_new_credentials_after_rejection(muse, store):
    gw = gateway(muse, store, "auth_later")
    run(gw.login(timeout_s=SIGN_IN_S))
    assert muse.login_checks == [False, True]
    assert len(store.saved) == 1


def test_login_auth_later_does_not_set_cookie_before_first_rejected_check(
    muse, store, monkeypatch
):
    real_cookies = BrowserContext.cookies
    cookie_reads = 0
    first_cookie_names: list[str] = []

    async def delayed_first_cookies(
        ctx: BrowserContext, *args: Any, **kwargs: Any
    ) -> Any:
        nonlocal cookie_reads
        cookie_reads += 1
        if cookie_reads == 1:
            await asyncio.sleep(0.65)
            assert muse.login_checks == []
        cookies = await real_cookies(ctx, *args, **kwargs)
        if cookie_reads == 1:
            first_cookie_names.extend(c.get("name", "") for c in cookies)
        return cookies

    monkeypatch.setattr(BrowserContext, "cookies", delayed_first_cookies)
    gw = gateway(muse, store, "auth_later")
    run(gw.login(timeout_s=SIGN_IN_S))
    assert AUTH_COOKIE_NAME not in first_cookie_names
    assert muse.login_checks == [False, True]
    assert len(store.saved) == 1


def test_login_does_not_save_credentials_changed_during_verification(
    muse, store, monkeypatch
):
    async def changed_state(ctx: BrowserContext, **kwargs: Any) -> Any:
        await ctx.clear_cookies()
        await ctx.add_cookies(
            [{"url": muse.url("auth_login"), "name": "consent", "value": "yes"}]
        )
        return await REAL_STORAGE_STATE(ctx, **kwargs)

    monkeypatch.setattr(BrowserContext, "storage_state", changed_state)
    gw = gateway(muse, store, "auth_login")
    problem = problem_of(lambda: run(gw.login(timeout_s=3)))
    assert slug(problem) == "login-timeout"
    assert muse.login_checks == [True, False]
    assert store.saved == []


@pytest.mark.parametrize("scenario", ["auth_rejected", "auth_denied"])
def test_login_without_valid_credentials_is_login_timeout(muse, store, scenario):
    gw = gateway(muse, store, scenario, Short)
    problem = problem_of(lambda: asyncio.run(gw.login(timeout_s=0.3)))
    assert slug(problem) == "login-timeout"
    assert store.saved == []


class ClosesWindow(Short):
    """The user closes the window before the chat shows."""

    async def _goto(self, page: Any, chat: Any = ChatChoice.MAIN) -> None:
        await super()._goto(page, chat)
        await page.context.close()


async def closed_state(self: Any, **kwargs: Any) -> None:
    raise PlaywrightError("Target page, context or browser has been closed")


@pytest.mark.parametrize("when", ["before the chat shows", "while saving"])
def test_window_closed_during_login_is_login_timeout(muse, store, monkeypatch, when):
    if when == "while saving":
        monkeypatch.setattr(BrowserContext, "storage_state", closed_state)
        gw: Fast = gateway(muse, store, "auth_login")
    else:
        gw = gateway(muse, store, "nocomposer", ClosesWindow)
    problem = problem_of(lambda: run(gw.login(timeout_s=SIGN_IN_S)))
    assert slug(problem) == "login-timeout"
    assert "closed" in problem.detail
    assert store.saved == []


# -- usage


@pytest.mark.parametrize("scenario", ["audio", "audio&es", "audio&ja"])
def test_read_usage_from_settings(muse, store, scenario):
    gw = gateway(muse, store, scenario)
    usage = _run(gw, gw.read_usage())
    assert usage.plan == "Muse Free"
    assert usage.percent_used == 1


def test_read_usage_without_response_is_usage_unavailable(muse, store):
    gw = gateway(muse, store, "nousage", ShortLoad)
    problem = problem_of(lambda: _run(gw, gw.read_usage()))
    assert slug(problem) == "usage-unavailable"


def test_read_usage_without_settings_button_is_usage_unavailable(muse, store):
    gw = gateway(muse, store, "nosettings", ShortLoad)
    problem = problem_of(lambda: _run(gw, gw.read_usage()))
    assert slug(problem) == "usage-unavailable"


def test_read_usage_without_session_is_not_logged_in(tmp_path):
    gw = PlaywrightGateway(SessionStore(tmp_path / "home"))
    assert slug(problem_of(lambda: asyncio.run(gw.read_usage()))) == "not-logged-in"


def test_a_browser_failure_during_upload_is_retryable(store):
    class Crashed:
        async def wait_for_function(self, *args: Any, **kwargs: Any) -> None:
            raise PlaywrightError("Target crashed")

    gw = PlaywrightGateway(store)
    problem = problem_of(lambda: run(gw._await_send(Crashed(), 1)))  # type: ignore[arg-type]
    assert slug(problem) == "network"
    assert problem.retryable is True


def test_a_lone_row_with_our_start_but_other_words_is_not_ours(muse, store):
    gw = gateway(muse, store, "stranger", Short)
    assert slug(problem_of(lambda: generate(gw))) == "submit-unconfirmed"


# -- the notice of a reached media limit, as recorded in OKF-011.


class LongQuiet(Fast):
    """A run that waited for the quiet time would outlast the test."""

    quiet_s = media_quiet_s = reply_quiet_s = 60.0


@pytest.mark.parametrize("scenario", ["limit", "limit&nobutton"])
def test_a_media_limit_notice_ends_the_run_at_once_as_quota_exhausted(
    muse, store, scenario
):
    problem = problem_of(lambda: generate(gateway(muse, store, scenario, LongQuiet)))
    assert slug(problem) == "quota-exhausted"
    assert problem.retryable is False
    assert problem.detail == (
        "Muse reports that the weekly video generation limit is reached; "
        "it shows no reset time"
    )
    # The plan's own usage does not show this limit, so it is not read.
    assert (muse.submissions, muse.usage_reads) == (1, 0)


@pytest.mark.parametrize(
    "scenario",
    [
        "limit&plain",  # the same words in an answer, without the notice's marker
        "limit&notice=It+says:+You've+reached+your+weekly+video+generation+limit.",
        "limit&notice=Your+plan+has+a+weekly+video+generation+limit.",
    ],
)
def test_words_about_a_limit_are_not_the_notice(muse, store, scenario):
    problem = problem_of(lambda: generate(gateway(muse, store, scenario)))
    assert slug(problem) == "no-media"
    assert muse.submissions == 1


# -- quota after a text reply. muse.ai's answer to a used-up plan quota is not observed:
# the reply and the status "EXHAUSTED" are invented.

REPLY_SCENARIO = "textonly&reply=No+audio+today."


def test_a_text_reply_with_the_quota_used_up_is_quota_exhausted(muse, store):
    muse.usage_body = make_usage_body(100, "EXHAUSTED")
    problem = problem_of(lambda: generate(gateway(muse, store, REPLY_SCENARIO)))
    assert slug(problem) == "quota-exhausted"
    assert problem.retryable is False
    # Muse's reply stays out, so --no-content-reads has nothing to withhold.
    assert problem.detail == (
        "100% of the weekly quota used, status EXHAUSTED; "
        "resets 2026-06-01T00:00:00+00:00"
    )
    assert (muse.submissions, muse.usage_reads) == (1, 1)


@pytest.mark.parametrize(
    ("percent", "status"), [(100, "SUFFICIENT"), (99, "EXHAUSTED")]
)
def test_a_text_reply_with_quota_left_stays_no_media_and_names_the_status(
    muse, store, percent, status
):
    muse.usage_body = make_usage_body(percent, status)
    problem = problem_of(lambda: generate(gateway(muse, store, REPLY_SCENARIO)))
    assert slug(problem) == "no-media"
    assert problem.detail == f"No audio today.; quota status: {status}"


@pytest.mark.parametrize(
    "body",
    [
        b'1:{"success":true,"subscription":{}}',
        make_usage_body("100", "EXHAUSTED"),
    ],
    ids=["other shape", "percent as text"],
)
def test_a_failed_usage_read_leaves_no_media(muse, store, body):
    muse.usage_body = body
    gw = gateway(muse, store, REPLY_SCENARIO, ShortLoad)
    problem = problem_of(lambda: generate(gw))
    assert slug(problem) == "no-media"
    assert problem.detail == "No audio today."
    assert muse.submissions == 1


def test_a_rate_limited_usage_read_leaves_no_media(muse, store, monkeypatch):
    # "not sent" must not replace the problem of a prompt that was sent.
    async def limited(self: Any, page: Page) -> str:
        raise rate_limited.not_sent("HTTP status 429")

    monkeypatch.setattr(PlaywrightGateway, "_settings_payload", limited)
    problem = problem_of(lambda: generate(gateway(muse, store, REPLY_SCENARIO)))
    assert slug(problem) == "no-media"
    assert problem.detail == "No audio today."


def test_a_usage_read_that_never_ends_leaves_no_media(muse, store, monkeypatch):
    async def hang(self: Any, page: Page) -> str:
        await asyncio.sleep(3600)
        return ""

    monkeypatch.setattr(PlaywrightGateway, "_settings_payload", hang)
    gw = gateway(muse, store, REPLY_SCENARIO, ShortLoad)
    problem = problem_of(lambda: generate(gw))
    assert slug(problem) == "no-media"
    assert problem.detail == "No audio today."


def test_login_survives_one_failed_check(muse, store, monkeypatch):
    answers: list[Any] = [network.not_sent("no answer"), True]

    async def check(*_: Any) -> bool:
        answer = answers.pop(0)
        if isinstance(answer, MuseProblem):
            raise answer
        return answer

    monkeypatch.setattr(navigation, "authenticated", check)
    run(gateway(muse, store, "auth_login").login(timeout_s=SIGN_IN_S))
    assert answers == []
    assert len(store.saved) == 1


def test_login_stops_at_once_when_muse_limits_the_checks(muse, store, monkeypatch):
    async def check(*_: Any) -> bool:
        raise rate_limited.not_sent("too many requests")

    monkeypatch.setattr(navigation, "authenticated", check)
    gw = gateway(muse, store, "auth_login")
    assert (
        slug(problem_of(lambda: run(gw.login(timeout_s=SIGN_IN_S)))) == "rate-limited"
    )


def test_login_pauses_when_the_cookies_change_during_every_check(
    muse, store, monkeypatch
):
    checks = []

    async def check(header: str, *_: Any) -> bool:
        checks.append(header)
        return True

    async def changed_state(ctx: BrowserContext, **kwargs: Any) -> Any:
        state = await REAL_STORAGE_STATE(ctx, **kwargs)
        cookie = {
            "url": muse.url("auth_login"),
            "name": "tick",
            "value": str(len(checks)),
        }
        await ctx.add_cookies([cast(Any, cookie)])
        return state

    monkeypatch.setattr(navigation, "authenticated", check)
    monkeypatch.setattr(BrowserContext, "storage_state", changed_state)
    gw = gateway(muse, store, "auth_login")
    gw.poll_s = 0.25
    assert slug(problem_of(lambda: run(gw.login(timeout_s=1)))) == "login-timeout"
    assert 1 <= len(checks) <= 5


def test_login_checks_a_cookie_again_that_changed_back(muse, store, monkeypatch):
    # The cookies read A, then B at the confirming read, then A from there on.
    a, b = ([{"name": "s", "value": v, "domain": "127.0.0.1"}] for v in "AB")
    reads = [a, b]

    async def cookies(*_: Any) -> Any:
        return reads.pop(0) if reads else a

    async def check(*_: Any) -> bool:
        return True

    monkeypatch.setattr(navigation, "authenticated", check)
    monkeypatch.setattr(BrowserContext, "cookies", cookies)
    run(gateway(muse, store, "auth_login").login(timeout_s=SIGN_IN_S))
    assert len(store.saved) == 1


def test_login_that_never_reaches_muse_says_why(muse, store, monkeypatch):
    async def check(*_: Any) -> bool:
        raise network.not_sent("no answer from the host")

    monkeypatch.setattr(navigation, "authenticated", check)
    problem = problem_of(
        lambda: run(gateway(muse, store, "auth_login").login(timeout_s=1))
    )
    assert slug(problem) == "login-timeout"
    assert "no answer from the host" in problem.detail


# -- send_message: text replies through the same turn tracker


def send_chat(
    gw: PlaywrightGateway,
    text: str = "What does Auto voice mean?",
    chat: ChatTarget = ChatChoice.MAIN,
    timeout_s: float = 5.0,
) -> ChatReply:
    return _run(gw, gw.send_message(ChatPrompt(text, chat, timeout_s)))


def test_chat_send_returns_text_reply_and_ignores_later_turn_card(muse, store):
    gw = gateway(muse, store, "textonly&reply=Auto+picks+a+voice.")
    reply = send_chat(gw)
    assert reply == ChatReply("Auto picks a voice.", None, False)
    assert muse.submissions == 1


def test_chat_send_joins_multiple_reply_rows_with_blank_line(muse, store):
    gw = gateway(
        muse, store, "textonly&reply=First+paragraph.&reply2=Second+paragraph."
    )
    reply = send_chat(gw)
    assert reply == ChatReply("First paragraph.\n\nSecond paragraph.", None, False)
    assert muse.submissions == 1


def test_chat_send_side_chats_and_missing_chat(muse, store):
    gw = gateway(muse, store, "textonly&reply=In+side+chat.")
    assert send_chat(gw, chat=ChatChoice.NEW) == ChatReply(
        "In side chat.", ConversationId("side-1"), False
    )
    assert send_chat(gw, chat=ConversationId("side-1")) == ChatReply(
        "In side chat.", ConversationId("side-1"), False
    )
    muse.reset()
    problem = problem_of(lambda: send_chat(gw, chat=ConversationId("missing")))
    assert slug(problem) == "not-found"
    assert muse.submissions == 0


def test_chat_send_reports_media_without_downloading(muse, store):
    assert send_chat(gateway(muse, store, "audio")) == ChatReply(
        "Here is your audio:", None, True
    )
    assert send_chat(gateway(muse, store, "image")) == ChatReply("", None, True)


@pytest.mark.parametrize("scenario", ["limit", "limit&nobutton"])
def test_chat_send_media_limit_notice_is_quota_exhausted(muse, store, scenario):
    gw = gateway(muse, store, scenario, LongQuiet)
    problem = problem_of(lambda: send_chat(gw))
    assert slug(problem) == "quota-exhausted"
    assert problem.retryable is False
    assert (muse.submissions, muse.usage_reads) == (1, 0)


def test_chat_send_timeout_after_submission_says_message_may_have_been_sent(
    muse, store
):
    problem = problem_of(lambda: send_chat(gateway(muse, store, "slow"), timeout_s=0.5))
    assert slug(problem) == "generation-timeout"
    assert problem.retryable is False
    assert "may have been sent" in problem.detail
    assert muse.submissions == 1


def test_chat_send_unconfirmed_submission_says_message_may_have_been_sent(muse, store):
    problem = problem_of(
        lambda: send_chat(gateway(muse, store, "stranger", Short), timeout_s=1.0)
    )
    assert slug(problem) == "submit-unconfirmed"
    assert problem.retryable is False
    assert "may have been sent" in problem.detail
    assert muse.submissions == 1


def test_chat_send_lost_row_is_ambiguous_result(muse, store):
    problem = problem_of(
        lambda: send_chat(gateway(muse, store, "vanish"), timeout_s=10.0)
    )
    assert slug(problem) == "ambiguous-result"
    assert problem.retryable is False
    assert muse.submissions == 1
