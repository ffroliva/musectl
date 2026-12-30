"""Integration tests: every CLI leaf command through local Chromium to disk."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import sys
import time
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path
from typing import Any, TypeVar, cast
from urllib.parse import quote

import pytest
from playwright.async_api import Browser, Page
from playwright.async_api import Error as PlaywrightError

from musectl.adapters.browser import navigation
from musectl.adapters.browser.navigation import _first_page
from musectl.adapters.lock import FileLock
from musectl.adapters.session_store import SessionStore
from musectl.cli import Deps, run
from musectl.configurator import default_deps
from musectl.domain.conversation import MessageRole
from musectl.domain.problem import not_logged_in
from musectl.domain.search import SearchHit
from tests.adapters.fake_muse import (
    AUTH_COOKIE_NAME,
    AUTH_COOKIE_VALUE,
    DEFAULT_MP4,
    DEFAULT_WEBP,
    BrowserPool,
    FakeMuse,
    Fast,
    make_usage_body,
    start_fake_muse,
)

F = TypeVar("F", bound=Callable[..., Any])


PNG_REF = b"\x89PNG\r\n\x1a\n"


def covers(*commands: str) -> Callable[[F], F]:
    """Tag an integration test with the leaf CLI command paths it exercises."""

    def decorate(fn: F) -> F:
        fn.__integration_commands__ = commands  # type: ignore[attr-defined]
        return fn

    return decorate


@covers("feed show")
def test_feed_show_reads_offline_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from datetime import UTC, datetime

    from musectl.adapters.session_store import default_home
    from musectl.adapters.sqlite.conversations import CacheStore
    from musectl.domain.feed import FeedItem

    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    cache = CacheStore(default_home() / "cache.db", "store")
    cache.remember_account_key("account")
    cache.save_feed(
        "account",
        [FeedItem("id", "daily", "Title", "Body", datetime.now(UTC), None, ())],
    )
    assert (
        run(
            ["feed", "show", "--json"],
            lambda: pytest.fail("offline command requested deps"),
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["items"][0]["id"] == "id"
    output = tmp_path / "feed.json"
    assert (
        run(
            ["feed", "show", "--json", "--out-file", str(output)],
            lambda: pytest.fail("offline command requested deps"),
        )
        == 0
    )
    assert json.loads(output.read_text(encoding="utf-8"))["items"][0]["id"] == "id"
    assert capsys.readouterr().out.strip() == json.dumps({"message": f"Wrote {output}"})


@covers("feed sync")
def test_feed_sync_makes_one_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from contextlib import nullcontext
    from datetime import UTC, datetime

    from musectl.adapters.session_store import default_home
    from musectl.adapters.sqlite.conversations import CacheStore
    from musectl.domain.feed import FeedItem
    from tests.conftest import FakeGateway
    from tests.memory_history import MemoryHistory

    class Port:
        calls = 0

        async def read_feed(self, timezone: str):
            self.calls += 1
            return [
                FeedItem("id", "daily", "Title", "Body", datetime.now(UTC), None, ())
            ]

        async def account_key(self):
            return "account"

    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    cache = CacheStore(default_home() / "cache.db", "store")
    port = Port()
    deps = Deps(
        FakeGateway(),
        nullcontext,
        MemoryHistory(),
        feed=port,
        cache=lambda: cache,
    )
    assert run(["feed", "sync", "--json"], lambda: deps) == 0
    assert port.calls == 1
    assert json.loads(capsys.readouterr().out)["new"] == 1


@covers("feed sync")
def test_feed_sync_refuses_cache_off_before_port_calls(tmp_path: Path, capsys) -> None:
    from contextlib import nullcontext

    from musectl.adapters.sqlite import CacheStore
    from tests.conftest import FakeGateway
    from tests.memory_history import MemoryHistory

    class Port:
        calls = 0

        async def read_feed(self, timezone: str):
            self.calls += 1
            return []

        async def account_key(self):
            self.calls += 1
            return "account"

    port = Port()
    cache = CacheStore(tmp_path / "cache.db", "off")
    deps = Deps(
        FakeGateway(), nullcontext, MemoryHistory(), feed=port, cache=lambda: cache
    )
    assert run(["--transport", "noise", "feed", "sync"], lambda: deps) != 0
    assert port.calls == 0


@covers("auth list", "auth use")
def test_auth_use_then_list_against_a_real_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    (tmp_path / "session.json").write_text("{}")  # a home made before profiles
    assert run(["auth", "list", "--json"], default_deps) == 0
    assert json.loads(capsys.readouterr().out)["current"] == "default"
    (tmp_path / "profile_denon82").mkdir()
    assert run(["auth", "list", "--json"], default_deps) == 0
    assert json.loads(capsys.readouterr().out)["current"] is None  # two, none chosen
    assert run(["auth", "use", "denon82", "--json"], default_deps) == 0
    capsys.readouterr()
    assert run(["auth", "list", "--json"], default_deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["current"] == "denon82"
    assert body["profiles"] == [
        {
            "name": "default",
            "signed_in": True,
            "current": False,
            "account": None,
            "same_as": [],
        },
        {
            "name": "denon82",
            "signed_in": False,
            "current": True,
            "account": None,
            "same_as": [],
        },
    ]


@covers("history list")
def test_history_list_json_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from musectl.adapters.history_sqlite import SqliteHistory
    from musectl.domain.history import RunOutcome, RunStart
    from musectl.domain.media import MediaKind

    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    history = SqliteHistory(tmp_path / "home" / "history.db", "store")
    run_id = history.start(RunStart("voice tts", MediaKind.AUDIO, "private", "cli"))
    saved_path = str(tmp_path / "result.mp3")
    history.finish(
        run_id,
        RunOutcome(
            "ok", None, None, saved_path, "mp3", 4, None, None, None, 1.0, None, None
        ),
    )
    assert (
        run(
            ["history", "list", "--json"],
            lambda: pytest.fail("offline command requested deps"),
        )
        == 0
    )
    body = json.loads(capsys.readouterr().out)
    assert set(body) == {"runs"}
    assert body["runs"][0]["path"] == saved_path
    assert "session_url" not in body["runs"][0]


@covers("history show", "image i2i")
def test_the_printed_record_is_the_one_history_show_returns(
    muse, _pool, store, tmp_path, capsys, monkeypatch
) -> None:
    refs = [tmp_path / "in" / "first.png", tmp_path / "in" / "second.png"]
    refs[0].parent.mkdir()
    for index, ref in enumerate(refs):
        ref.write_bytes(PNG_REF + bytes([index]))
    argv = ["image", "i2i", "warmer light", "--aspect", "16:9", "--chat", "new"]
    argv += ["--ref", str(refs[0]), "--ref", str(refs[1])]
    code, body = _run_json(
        [*argv, "--out-dir", str(tmp_path / "out"), "--json"],
        _deps(muse, store, "e2e-image", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    record = body["record"]
    saved = Path(body["path"]).read_bytes()
    assert record["tool"]["version"] == version("musectl")
    assert record["prompt"] == "warmer light"
    assert record["options"]["aspect"] == "16:9"
    assert record["ids"]["conversation"] == "side-1"
    assert record["result"]["sha256"] == hashlib.sha256(saved).hexdigest()
    assert [(r["name"], r["sha256"]) for r in record["references"]] == [
        (ref.name, hashlib.sha256(ref.read_bytes()).hexdigest()) for ref in refs
    ]
    assert str(tmp_path) not in json.dumps(record["references"])

    monkeypatch.setenv("MUSECTL_HOME", str(store.home))
    assert (
        run(
            ["history", "show", str(record["ids"]["run"]), "--json"],
            lambda: pytest.fail("offline command requested deps"),
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == record


@covers("history show", "image t2i")
def test_a_failed_run_prints_and_keeps_its_record(
    muse, _pool, store, tmp_path, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(E2EGateway, "media_quiet_s", 0.3)
    code, body = _run_json(
        ["image", "t2i", "a harbour", "--out-dir", str(tmp_path / "out"), "--json"],
        _deps(muse, store, "textonly&reply=Not+today.", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 43
    record = body["record"]
    assert (record["status"], record["prompt"]) == ("failed", "a harbour")
    assert record["problem"] == {
        "type": body["error"]["type"],
        "detail": body["error"]["detail"],
    }
    monkeypatch.setenv("MUSECTL_HOME", str(store.home))
    assert (
        run(
            ["history", "show", str(record["ids"]["run"]), "--json"],
            lambda: pytest.fail("offline command requested deps"),
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == record


@covers("history show")
def test_history_show_refuses_an_unknown_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    assert (
        run(
            ["history", "show", "99"],
            lambda: pytest.fail("offline command requested deps"),
        )
        == 2
    )
    assert "no run 99" in capsys.readouterr().err


@covers("history clear")
def test_history_clear_requires_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    assert (
        run(["history", "clear"], lambda: pytest.fail("offline command requested deps"))
        == 2
    )
    assert "requires --yes" in capsys.readouterr().err


@covers("config set", "config get", "config unset", "config list", "config path")
def test_config_commands_lifecycle_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    (tmp_path / "work").mkdir()
    monkeypatch.chdir(tmp_path / "work")
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("MUSECTL_TRANSPORT", raising=False)
    no_deps = lambda: pytest.fail("offline command requested deps")

    assert (
        run(["config", "set", "MUSECTL_TRANSPORT", "browser", "--json"], no_deps) == 0
    )
    assert run(["config", "get", "MUSECTL_TRANSPORT", "--json"], no_deps) == 0
    assert run(["config", "list", "--json"], no_deps) == 0
    assert run(["config", "path", "--json"], no_deps) == 0
    assert run(["config", "unset", "MUSECTL_TRANSPORT", "--json"], no_deps) == 0
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert lines[1]["effective"] == "browser"
    assert lines[3]["path"].endswith(".env")
    assert lines[4] == {"key": "MUSECTL_TRANSPORT", "removed": True}
    assert run(["config", "set", "MUSECTL_TRANSPORT", "carrier"], no_deps) == 2


@covers("telemetry status", "telemetry show", "telemetry on", "telemetry off")
def test_telemetry_commands_lifecycle_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("MUSECTL_HOME", str(home))
    monkeypatch.delenv("MUSECTL_TELEMETRY", raising=False)
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)
    no_deps = lambda: pytest.fail("offline command requested deps")

    assert run(["telemetry", "status", "--json"], no_deps) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["enabled"] is True
    assert status["weeks_stored"] == 0

    # Running history list records local telemetry.
    assert run(["history", "list", "--json"], no_deps) == 0
    capsys.readouterr()

    assert run(["telemetry", "show", "--weeks", "4", "--json"], no_deps) == 0
    shown = json.loads(capsys.readouterr().out)
    assert len(shown["weeks"]) == 1
    week = next(iter(shown["weeks"].values()))
    assert week["command"] == {"history list": 1}

    assert run(["telemetry", "off", "--delete", "--json"], no_deps) == 0
    off = json.loads(capsys.readouterr().out)
    assert off["enabled"] is False
    assert off["deleted"] is True
    assert not (home / "telemetry.db").exists()
    assert (home / "telemetry.off").is_file()

    assert run(["telemetry", "on", "--json"], no_deps) == 0
    on = json.loads(capsys.readouterr().out)
    assert on["enabled"] is True
    assert on["removed_sentinel"] is True
    assert not (home / "telemetry.off").exists()


@covers("mcp setup")
def test_mcp_setup_merges_into_a_temporary_codex_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    import tomllib

    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    config = tmp_path / "codex" / "config.toml"
    config.parent.mkdir()
    config.write_text('model = "x"\n', encoding="utf-8")
    argv = ["mcp", "setup", "--target", "codex", "--json"]
    no_deps = lambda: pytest.fail("offline command requested deps")

    assert run(argv, no_deps) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok",
        "target": "codex",
        "config": str(config),
        "changed": True,
    }
    assert tomllib.loads(config.read_text(encoding="utf-8"))["mcp_servers"] == {
        "musectl": {"command": "uvx", "args": ["musectl", "mcp", "run"]}
    }

    assert run(argv, no_deps) == 0  # a second run leaves the entry alone
    assert json.loads(capsys.readouterr().out)["changed"] is False

    config.write_text("not = [toml", encoding="utf-8")
    assert run(argv, no_deps) == 2
    assert json.loads(capsys.readouterr().out)["error"]["type"].endswith(
        "#invalid-input"
    )


@pytest.fixture(scope="module")
def _pool() -> Iterator[BrowserPool]:
    pool = BrowserPool()
    try:
        pool.start()
        yield pool
    finally:
        pool.stop()


class E2EGateway(Fast):
    """Real ``PlaywrightGateway`` reusing the module Chromium with isolated contexts."""

    def __init__(self, store: SessionStore, url: str, browser: Browser) -> None:
        super().__init__(store, url=url)
        self._browser = browser

    @asynccontextmanager
    async def _page(self) -> AsyncGenerator[Page]:
        state = cast(Any, self.store.read())
        ctx = None
        try:
            try:
                ctx = await self._browser.new_context(storage_state=state)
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


@pytest.fixture(scope="module")
def _server() -> Iterator[FakeMuse]:
    with start_fake_muse() as server:
        yield server


@pytest.fixture
def muse(_server: FakeMuse) -> FakeMuse:
    _server.reset()
    return _server


@pytest.fixture
def store(tmp_path: Path) -> SessionStore:
    session = SessionStore(tmp_path / "home")
    session.save({"cookies": [], "origins": []})
    return session


def test_gateway_loads_saved_storage_state(
    muse: FakeMuse, _pool: BrowserPool, store: SessionStore
) -> None:
    store.save(
        {
            "cookies": [
                {
                    "name": "saved-session",
                    "value": "from-storage-state",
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
    assert _pool.browser is not None
    gateway = E2EGateway(store, muse.url("e2e-audio"), _pool.browser)

    async def has_saved_cookie() -> bool:
        async with gateway._page() as page:
            cookies = await page.context.cookies()
            return any(
                cookie.get("name") == "saved-session"
                and cookie.get("value") == "from-storage-state"
                for cookie in cookies
            )

    assert _pool.loop.run_until_complete(has_saved_cookie())


@pytest.fixture
def ref_image(tmp_path: Path) -> Path:
    path = tmp_path / "ref.png"
    path.write_bytes(PNG_REF)
    return path


def _deps(
    muse: FakeMuse, session: SessionStore, scenario: str, pool: BrowserPool
) -> Deps:
    assert pool.browser is not None
    gw = E2EGateway(session, url=muse.url(scenario), browser=pool.browser)
    from musectl.adapters.history_sqlite import SqliteHistory

    return Deps(
        gw,
        lambda: FileLock(session.lock_path),
        SqliteHistory(session.home / "history.db", "store"),
        remove_profile=session.remove_home,
    )


def _run_json(
    argv: list[str],
    deps: Deps,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    pool: BrowserPool,
) -> tuple[int, dict[str, Any]]:
    monkeypatch.setattr(asyncio, "run", pool.loop.run_until_complete)
    monkeypatch.setattr(navigation, "async_playwright", pool.driver)
    code = run(argv, deps)
    captured = capsys.readouterr()
    assert captured.err == ""
    return code, json.loads(captured.out)


@covers("auth login", "auth status", "auth logout")
def test_auth_login_status_logout_lifecycle(
    muse: FakeMuse,
    _pool: BrowserPool,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SessionStore(tmp_path / "fresh-home")
    assert not session.state_path.exists()

    code, body = _run_json(
        ["auth", "login", "--json"],
        _deps(muse, session, "auth_login", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert body == {
        "status": "ok",
        "profile": "default",
        "logged_in": True,
        "cookie_domains_kept": ["127.0.0.1"],
        "cookie_domains_dropped": [],
    }
    assert session.state_path.is_file()
    assert list(session.home.glob("*profile*")) == []
    saved = session.read()
    assert any(
        c["name"] == AUTH_COOKIE_NAME and c["value"] == AUTH_COOKIE_VALUE
        for c in saved["cookies"]
    )

    # Status must succeed using only the storage state saved by login.
    code, body = _run_json(
        ["auth", "status", "--json"],
        _deps(muse, session, "auth_session", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert body == {
        "status": "ok",
        "profile": "default",
        "logged_in": True,
        "transport": "browser",
    }
    assert muse.authed_checks == 1

    code, body = _run_json(
        ["auth", "logout", "--json", "--yes"],
        _deps(muse, session, "auth_session", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert body == {"status": "ok", "profile": "default", "removed": True}
    assert not session.state_path.exists()
    assert not session.home.exists()

    code, body = _run_json(
        ["auth", "status", "--json"],
        _deps(muse, session, "auth_session", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 3
    assert body["status"] == "fail"
    assert body["error"]["type"].endswith("#not-logged-in")
    assert body["error"]["exit_code"] == 3


@covers("voice tts")
@pytest.mark.parametrize(
    ("scenario", "slug"),
    [
        ("other-shortened", "submit-unconfirmed"),
        ("e2e-audio&conflict=transient", "ambiguous-result"),
    ],
)
def test_foreign_result_is_not_saved(
    muse, _pool, store, tmp_path, capsys, monkeypatch, scenario, slug
):
    monkeypatch.setattr(E2EGateway, "accept_timeout_s", 0.5)
    target = tmp_path / "foreign.mp3"
    argv = [
        "voice",
        "tts",
        "A detailed description. " * (40 if scenario == "other-shortened" else 1),
        "--voice",
        "Calming Shawl",
        "--out-file",
        str(target),
        "--json",
    ]
    from musectl.adapters.output import FileOutput

    monkeypatch.setattr(
        FileOutput, "write", lambda *args: pytest.fail("unexpected write")
    )
    deps = _deps(muse, store, scenario, _pool)
    code, body = _run_json(argv, deps, capsys, monkeypatch, _pool)
    assert code == 44
    assert deps.history.runs(1, True)[0].problem_type == slug
    assert body["error"]["type"].endswith("#" + slug)
    assert body["error"]["retryable"] is False
    assert not target.exists()
    assert muse.submissions == 1


# A page load Muse refuses, with the full chat page unless the body is empty.
BLOCKED_LOADS = [
    ("status=429", "rate-limited", 42),
    ("status=429&empty=1", "rate-limited", 42),
    ("status=401", "not-logged-in", 3),
    ("status=403", "not-logged-in", 3),
    ("status=503", "network", 42),
    ("status=503&empty=1", "network", 42),
]


@covers("voice tts", "image t2i", "video t2v")
@pytest.mark.parametrize(
    ("argv", "scenario"),
    [
        (["voice", "tts", "Hello there.", "--voice", "Helio"], "e2e-audio"),
        (["image", "t2i", "a quiet harbour"], "e2e-image"),
        (["video", "t2v", "a lighthouse beam turns"], "e2e-video"),
    ],
)
@pytest.mark.parametrize(("blocked", "slug", "exit_code"), BLOCKED_LOADS)
def test_blocked_page_load_sends_nothing(
    muse,
    _pool,
    store,
    tmp_path,
    capsys,
    monkeypatch,
    argv,
    scenario,
    blocked,
    slug,
    exit_code,
):
    out = tmp_path / "out"
    code, body = _run_json(
        [*argv, "--out-dir", str(out), "--json"],
        _deps(muse, store, f"{scenario}&{blocked}", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert muse.submissions == 0
    assert code == exit_code
    assert body["error"]["type"].endswith("#" + slug)
    assert [path for path in out.rglob("*") if path.is_file()] == []


@covers("credits", "auth status")
@pytest.mark.parametrize("argv", [["credits"], ["auth", "status"]])
@pytest.mark.parametrize(("blocked", "slug", "exit_code"), BLOCKED_LOADS)
def test_blocked_page_load_ends_a_browser_read(
    muse, _pool, store, capsys, monkeypatch, argv, blocked, slug, exit_code
):
    code, body = _run_json(
        ["--transport", "browser", *argv, "--json"],
        _deps(muse, store, f"e2e-audio&{blocked}", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == exit_code
    assert body["error"]["type"].endswith("#" + slug)


@covers("auth status")
@pytest.mark.parametrize("status", [401, 403])
def test_auth_status_names_the_refused_page_load_status(
    muse, _pool, store, capsys, monkeypatch, status
):
    code, body = _run_json(
        ["--transport", "browser", "auth", "status", "--json"],
        _deps(muse, store, f"e2e-audio&status={status}", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 3
    assert f"HTTP status {status}" in body["error"]["detail"]


@covers("credits", "auth status", "voice tts")
@pytest.mark.parametrize(
    "argv",
    [
        ["credits"],
        ["auth", "status"],
        ["voice", "tts", "Hello there.", "--voice", "Helio"],
    ],
)
def test_a_server_error_page_load_is_network(
    muse, _pool, store, capsys, monkeypatch, argv
):
    code, body = _run_json(
        ["--transport", "browser", *argv, "--json"],
        _deps(muse, store, "e2e-audio&status=503&empty=1", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert muse.submissions == 0
    assert code == 42
    assert body["error"]["type"].endswith("#network")
    assert "HTTP status 503" in body["error"]["detail"]


@covers("auth login")
@pytest.mark.parametrize("limited", ["page load", "sign-in check"])
def test_auth_login_stops_at_a_rate_limit(
    muse, _pool, tmp_path, capsys, monkeypatch, limited
):
    scenario = "auth_later"
    if limited == "page load":
        scenario += "&status=429"
    else:
        muse.check_status = 429
    session = SessionStore(tmp_path / "fresh-home")
    code, body = _run_json(
        ["auth", "login", "--json"],
        _deps(muse, session, scenario, _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 42
    assert body["error"]["type"].endswith("#rate-limited")
    assert not session.state_path.exists()


@covers("credits")
def test_credits_rate_limited_settings_request(muse, _pool, store, capsys, monkeypatch):
    muse.usage_status = 429
    monkeypatch.setattr(E2EGateway, "load_timeout_s", 2.0)
    code, body = _run_json(
        ["credits", "--json"],
        _deps(muse, store, "e2e-audio", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 42
    assert body["error"]["type"].endswith("#rate-limited")


@covers("credits")
def test_credits_ignores_another_limited_action_when_usage_arrives(
    muse, _pool, store, capsys, monkeypatch
):
    code, body = _run_json(
        ["credits", "--json"],
        _deps(muse, store, "other429", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0, body


@covers("auth login")
@pytest.mark.parametrize("status", [401, 403])
def test_auth_login_waits_past_a_refused_first_load(
    muse, _pool, tmp_path, capsys, monkeypatch, status
):
    session = SessionStore(tmp_path / "fresh-home")
    code, _ = _run_json(
        ["auth", "login", "--json"],
        _deps(muse, session, f"auth_later&status={status}", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert muse.login_checks == [False, True]
    assert session.state_path.is_file()


@covers("mcp run")
@pytest.mark.parametrize(
    ("status", "slug", "exit_code"),
    [(429, "rate-limited", 42), (401, "not-logged-in", 3), (403, "not-logged-in", 3)],
)
def test_mcp_generation_refused_at_page_load_is_not_a_sent_prompt(
    muse, _pool, store, tmp_path, capsys, monkeypatch, status, slug, exit_code
):
    from mcp import Client

    from musectl.mcp import server

    errors: list[dict[str, Any]] = []

    async def serve(mcp_server: Any) -> None:  # an in-memory client instead of stdio
        async with Client(mcp_server) as client:
            for tool, arguments in (
                ("musectl_voice_tts", {"text": "Hello there.", "voice": "Helio"}),
                ("musectl_generate_image", {"prompt": "a quiet harbour"}),
                ("musectl_generate_video", {"prompt": "a lighthouse"}),
            ):
                for _ in range(2):  # a repeat must not be a duplicate prompt
                    answer = await client.call_tool(tool, arguments)
                    assert answer.is_error
                    errors.append(answer.structured_content["error"])

    monkeypatch.setattr(server, "serve_stdio", serve)
    monkeypatch.setenv("MUSECTL_MCP_SPEND", "true")
    argv = ["mcp", "run", "--root", str(tmp_path / "out"), "--json"]
    code, _ = _run_json(
        [*argv, "--max-generations", "1"],  # used up if a refused call counted
        _deps(muse, store, f"e2e-audio&status={status}", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert muse.submissions == 0
    assert [(e["type"].rsplit("#", 1)[1], e["exit_code"]) for e in errors] == [
        (slug, exit_code)
    ] * 6


@covers("voice tts", "image t2i", "video t2v")
@pytest.mark.parametrize(
    "argv",
    [
        ["voice", "tts", "Hello there.", "--voice", "Helio"],
        ["image", "t2i", "a quiet harbour"],
        ["video", "t2v", "a lighthouse beam turns"],
    ],
    ids=["audio", "image", "video"],
)
@pytest.mark.parametrize(
    "reply", ["I cannot help with that request.", "You have used up your quota."]
)
def test_a_refusal_or_quota_reply_is_no_media_and_is_sent_once(
    muse, _pool, store, tmp_path, capsys, monkeypatch, argv, reply
):
    monkeypatch.setattr(E2EGateway, "media_quiet_s", 0.3)
    code, body = _run_json(
        [*argv, "--out-dir", str(tmp_path / "out"), "--json"],
        _deps(muse, store, f"textonly&reply={quote(reply)}", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    error = body["error"]
    assert code == 43
    assert error["type"].endswith("#no-media")
    assert error["detail"] == f"{reply}; quota status: SUFFICIENT"
    assert error["retryable"] is False
    assert muse.submissions == 1
    assert "refused the prompt" in error["remediation"]
    assert "quota may be used up" in error["remediation"]


@covers("voice tts", "image t2i", "video t2v")
@pytest.mark.parametrize(
    "argv",
    [
        ["voice", "tts", "Hello there.", "--voice", "Helio"],
        ["image", "t2i", "a quiet harbour"],
        ["video", "t2v", "a lighthouse beam turns"],
    ],
    ids=["audio", "image", "video"],
)
def test_a_text_reply_with_the_quota_used_up_is_quota_exhausted(
    muse, _pool, store, tmp_path, capsys, monkeypatch, argv
):
    monkeypatch.setattr(E2EGateway, "media_quiet_s", 0.3)
    muse.usage_body = make_usage_body(100, "EXHAUSTED")  # an invented status
    code, body = _run_json(
        [*argv, "--out-dir", str(tmp_path / "out"), "--json"],
        _deps(muse, store, "textonly&reply=Not+today.", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    error = body["error"]
    assert code == 47
    assert error["type"].endswith("#quota-exhausted")
    assert error["retryable"] is False
    assert "resets 2026-06-01T00:00:00+00:00" in error["detail"]
    assert muse.submissions == 1


@covers("mcp run")
def test_mcp_quota_exhausted_keeps_the_reset_time_without_content_reads(
    muse, _pool, store, tmp_path, capsys, monkeypatch
):
    from mcp import Client

    from musectl.mcp import server

    errors: list[dict[str, Any]] = []

    async def serve(mcp_server: Any) -> None:  # an in-memory client instead of stdio
        async with Client(mcp_server) as client:
            for tool, arguments in (
                ("musectl_voice_tts", {"text": "Hello there.", "voice": "Helio"}),
                ("musectl_generate_image", {"prompt": "a quiet harbour"}),
                ("musectl_generate_video", {"prompt": "a lighthouse"}),
            ):
                answer = await client.call_tool(tool, arguments)
                assert answer.structured_content is not None
                errors.append(answer.structured_content["error"])

    monkeypatch.setattr(server, "serve_stdio", serve)
    monkeypatch.setattr(E2EGateway, "media_quiet_s", 0.3)
    monkeypatch.setenv("MUSECTL_MCP_SPEND", "true")
    muse.usage_body = make_usage_body(100, "EXHAUSTED")  # an invented status
    argv = ["mcp", "run", "--root", str(tmp_path / "out"), "--no-content-reads"]
    code, _ = _run_json(
        [*argv, "--json"],
        _deps(muse, store, "textonly&reply=PRIVATE-REPLY", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    # The first refusal makes the later calls read usage before they send anything.
    assert muse.submissions == 1
    assert ["nothing was sent" in e["detail"] for e in errors] == [False, True, True]
    for error in errors:
        assert error["type"].endswith("#quota-exhausted")
        assert "resets 2026-06-01T00:00:00+00:00" in error["detail"]
        assert "PRIVATE-REPLY" not in json.dumps(error)
    assert len(errors) == 3


@covers("voice tts")
def test_existing_result_refused_before_submission(
    muse, _pool, store, tmp_path, capsys, monkeypatch
):
    target = tmp_path / "existing.mp3"
    target.write_bytes(b"original")
    argv = [
        "voice",
        "tts",
        "Hello",
        "--voice",
        "Helio",
        "--out-file",
        str(target),
        "--json",
    ]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-audio", _pool), capsys, monkeypatch, _pool
    )
    assert code == 2
    assert body["error"]["type"].endswith("#invalid-input")
    assert target.read_bytes() == b"original"
    assert muse.submissions == 0


@covers("voice tts")
def test_voice_tts_single_speaker(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "single.mp3"
    argv = [
        "voice",
        "tts",
        "Hello there.",
        "--voice",
        "Calming Shawl",
        "--out-file",
        str(target),
        "--json",
    ]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-audio", _pool), capsys, monkeypatch, _pool
    )
    assert code == 0
    assert body["status"] == "ok"
    assert body["format"] == "mp3"
    assert body["path"] == str(target)
    assert body["elapsed_seconds"] >= 0
    data = target.read_bytes()
    assert data.startswith(b"ID3")
    assert body["bytes"] == len(data)
    assert muse.submissions == 1
    assert "Hello there." in muse.prompts[0]
    assert "Calming Shawl" in muse.prompts[0]


@covers("voice tts")
def test_voice_tts_with_a_saved_styled_voice(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from musectl.adapters.voice_store import JsonCustomVoiceStore
    from musectl.domain.custom_voice import CustomVoice

    voices = JsonCustomVoiceStore(tmp_path / "custom-voices.json")
    voices.save((CustomVoice("Marcus", "Helio", 70, "deep, calm"),))
    target = tmp_path / "styled.mp3"
    argv = ["voice", "tts", "Hello there.\n\nGoodbye.", "--voice", "Marcus"]
    code, body = _run_json(
        [*argv, "--out-file", str(target), "--json"],
        replace(_deps(muse, store, "e2e-audio", _pool), custom_voices=lambda: voices),
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, body.get("status"), muse.submissions) == (0, "ok", 1)
    assert target.read_bytes().startswith(b"ID3")
    for part in (
        "--speaker Narrator=Helio",
        "Narrator=deep, calm",
        "--speed 70",
        "Narrator: Hello there.",
        "Narrator: Goodbye.",
    ):
        assert part in muse.prompts[0]


@covers("voice timings-model")
def test_voice_timings_model_uses_configured_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from musectl import configurator

    target = tmp_path / "model"
    monkeypatch.setattr(configurator, "install_timings_model", lambda: target)
    assert (
        run(["voice", "timings-model", "--json"], lambda: pytest.fail("offline")) == 0
    )
    assert json.loads(capsys.readouterr().out) == {"status": "ok", "path": str(target)}


@covers("voice tts")
def test_voice_tts_with_timings_writes_the_sidecar(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Aligner:
        def check(self) -> None:
            return None

        def align(self, audio: Path) -> tuple[int, str, list[tuple[str, float, float]]]:
            return 900, "en", [("hello", 0.1, 0.4), ("there", 0.5, 0.8)]

    target = tmp_path / "hello.mp3"
    argv = ["voice", "tts", "Hello there.", "--voice", "Calming Shawl"]
    argv += ["--out-file", str(target), "--timings", "--json"]
    deps = replace(_deps(muse, store, "e2e-audio", _pool), word_aligner=Aligner())
    code, body = _run_json(argv, deps, capsys, monkeypatch, _pool)
    assert code == 0
    assert body["timings_path"] == f"{target}.words.json"
    sidecar = json.loads(Path(body["timings_path"]).read_text(encoding="utf-8"))
    assert [word["text"] for word in sidecar["words"]] == ["Hello", "there."]
    assert muse.submissions == 1


@covers("voice tts")
def test_voice_tts_in_a_new_side_chat_reports_its_id(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    argv = ["voice", "tts", "Hello there.", "--voice", "Calming Shawl"]
    argv += ["--chat", "new", "--out-dir", str(tmp_path), "--json"]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-audio", _pool), capsys, monkeypatch, _pool
    )
    assert code == 0
    assert body["chat"] == "side-1"
    assert muse.pages[-1] == "/thread/new"
    assert muse.submissions == 1


@covers("voice tts")
def test_voice_tts_to_an_unknown_chat_sends_nothing(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    argv = ["voice", "tts", "Hello there.", "--voice", "Calming Shawl"]
    argv += ["--chat", "missing", "--out-dir", str(tmp_path), "--json"]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-audio", _pool), capsys, monkeypatch, _pool
    )
    assert code == 2
    assert body["error"]["type"].endswith("#not-found")
    assert muse.submissions == 0


@covers("voice tts")
def test_voice_tts_two_speakers(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_dir = tmp_path / "audio"
    argv = [
        "voice",
        "tts",
        "Alice: Hello there.\nBob: Good morning.",
        "--speaker",
        "Alice=Calming Shawl",
        "--speaker",
        "Bob=Helio",
        "--out-dir",
        str(out_dir),
        "--json",
    ]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-audio", _pool), capsys, monkeypatch, _pool
    )
    assert code == 0
    assert body["status"] == "ok"
    assert body["format"] == "mp3"
    saved = Path(body["path"])
    assert saved.parent == out_dir
    assert re.fullmatch(r"muse-tts-[0-9a-f]{8}\.mp3", saved.name)
    data = saved.read_bytes()
    assert data.startswith(b"ID3")
    assert body["bytes"] == len(data)
    assert muse.submissions == 1
    assert "--speaker Alice=Calming Shawl" in muse.prompts[0]
    assert "--speaker Bob=Helio" in muse.prompts[0]


@covers("image t2i")
def test_image_t2i(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_dir = tmp_path / "images"
    argv = [
        "image",
        "t2i",
        "a quiet harbour at dawn",
        "--aspect",
        "16:9",
        "--out",
        str(out_dir),
        "--json",
    ]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-image", _pool), capsys, monkeypatch, _pool
    )
    assert code == 0
    assert body["status"] == "ok"
    assert body["format"] == "webp"
    assert body["width"] == 1152
    assert body["height"] == 648
    assert body["duration_seconds"] is None
    assert body["elapsed_seconds"] >= 0
    saved = Path(body["path"])
    assert saved.parent == out_dir
    assert re.fullmatch(r"muse-t2i-[0-9a-f]{8}\.webp", saved.name)
    data = saved.read_bytes()
    assert data[:4] == b"RIFF"
    assert data[8:12] == b"WEBP"
    assert data == DEFAULT_WEBP
    assert body["bytes"] == len(data)
    assert (muse.submissions, muse.files) == (1, 0)
    assert "a quiet harbour at dawn" in muse.prompts[0]
    assert "16:9" in muse.prompts[0]


@covers("image i2i")
def test_image_i2i(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    ref_image: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "edited.webp"
    argv = [
        "image",
        "i2i",
        "add falling snow",
        "--ref",
        str(ref_image),
        "--aspect",
        "16:9",
        "--out-file",
        str(target),
        "--json",
    ]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-image", _pool), capsys, monkeypatch, _pool
    )
    assert code == 0
    assert body["status"] == "ok"
    assert body["format"] == "webp"
    assert body["width"] == 1152
    assert body["height"] == 648
    assert body["path"] == str(target)
    data = target.read_bytes()
    assert data[:4] == b"RIFF"
    assert data[8:12] == b"WEBP"
    assert body["bytes"] == len(data)
    assert (muse.submissions, muse.files) == (1, 1)
    assert "add falling snow" in muse.prompts[0]
    assert "16:9" in muse.prompts[0]


@covers("video t2v")
def test_video_t2v(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out_dir = tmp_path / "videos"
    argv = [
        "video",
        "t2v",
        "a lighthouse beam turns",
        "--aspect",
        "16:9",
        "--out-dir",
        str(out_dir),
        "--json",
    ]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-video", _pool), capsys, monkeypatch, _pool
    )
    assert code == 0
    assert body["status"] == "ok"
    assert body["format"] == "mp4"
    assert body["width"] == 1280
    assert body["height"] == 720
    assert body["duration_seconds"] == 10.0
    assert body["elapsed_seconds"] >= 0
    saved = Path(body["path"])
    assert saved.parent == out_dir
    assert re.fullmatch(r"muse-t2v-[0-9a-f]{8}\.mp4", saved.name)
    data = saved.read_bytes()
    assert data[4:8] == b"ftyp"
    assert data == DEFAULT_MP4
    assert body["bytes"] == len(data)
    assert (muse.submissions, muse.files) == (1, 0)
    assert "a lighthouse beam turns" in muse.prompts[0]
    assert "16:9" in muse.prompts[0]


@covers("video i2v")
def test_video_i2v(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    ref_image: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "animated.mp4"
    argv = [
        "video",
        "i2v",
        str(ref_image),
        "slow camera push in",
        "--out-file",
        str(target),
        "--json",
    ]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-video", _pool), capsys, monkeypatch, _pool
    )
    assert code == 0
    assert body["status"] == "ok"
    assert body["format"] == "mp4"
    assert body["width"] == 1280
    assert body["height"] == 720
    assert body["duration_seconds"] == 10.0
    assert body["path"] == str(target)
    data = target.read_bytes()
    assert data[4:8] == b"ftyp"
    assert body["bytes"] == len(data)
    assert (muse.submissions, muse.files) == (1, 1)
    assert "slow camera push in" in muse.prompts[0]


@covers("video r2v")
def test_video_r2v(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    ref_image: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    second_ref = tmp_path / "ref2.png"
    second_ref.write_bytes(PNG_REF)
    target = tmp_path / "referenced.mp4"
    argv = [
        "video",
        "r2v",
        "waves break on the shore",
        "--ref",
        str(ref_image),
        "--ref",
        str(second_ref),
        "--aspect",
        "16:9",
        "--out-file",
        str(target),
        "--json",
    ]
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-video", _pool), capsys, monkeypatch, _pool
    )
    assert code == 0
    assert body["status"] == "ok"
    assert body["format"] == "mp4"
    assert body["width"] == 1280
    assert body["height"] == 720
    assert body["duration_seconds"] == 10.0
    assert body["path"] == str(target)
    data = target.read_bytes()
    assert data[4:8] == b"ftyp"
    assert body["bytes"] == len(data)
    assert (muse.submissions, muse.files) == (1, 2)
    assert "waves break on the shore" in muse.prompts[0]
    assert "16:9" in muse.prompts[0]


@covers("credits")
def test_credits(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code, body = _run_json(
        ["credits", "--json"],
        _deps(muse, store, "e2e-audio", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert body["plan"] == "Muse Free"
    assert body["percent_used"] == 1
    assert body["quota_status"] == "SUFFICIENT"
    assert body["resets_at"] == "2026-06-01T00:00:00+00:00"


@covers("mcp run")
def test_mcp_run_serves_credits_from_the_page(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mcp import Client

    from musectl.mcp import server

    answers: list[Any] = []

    async def serve(mcp_server: Any) -> None:  # an in-memory client instead of stdio
        async with Client(mcp_server) as client:
            answers.append(await client.call_tool("musectl_get_credits", {}))

    monkeypatch.setattr(server, "serve_stdio", serve)
    code, body = _run_json(
        ["mcp", "run", "--root", str(tmp_path / "out"), "--json"],
        _deps(muse, store, "e2e-audio", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, body) == (0, {"status": "ok"})
    assert not answers[0].is_error
    assert answers[0].structured_content["plan"] == "Muse Free"
    assert answers[0].structured_content["resets_at"] == "2026-06-01T00:00:00+00:00"


@covers("demo")
def test_demo_saves_a_sample_without_a_gateway(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_deps() -> Deps:
        raise AssertionError("demo needs no gateway")

    argv = ["demo", "image", "--out-dir", str(tmp_path), "--json"]
    assert run(argv, no_deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["sample"] is True
    assert Path(body["path"]).stat().st_size == body["bytes"]
    assert body["width"] > body["height"] > 0
    assert body["command"].startswith("musectl image t2i ")
    assert body["reduced"] is True  # smaller than what Muse returns for the command

    assert run(["demo", "voice", "--out-file", str(tmp_path / "a.wav")], no_deps) == 2
    assert run(["demo", "voice", "--out-dir", str(tmp_path)], no_deps) == 0
    voice = capsys.readouterr().out
    assert "nothing was generated" in voice
    assert "smaller" not in voice
    assert run(["demo", "video", "--out-dir", str(tmp_path)], no_deps) == 0
    assert "smaller copy" in capsys.readouterr().out


@covers("update")
def test_update_refuses_a_copy_that_uv_did_not_install(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def no_deps() -> Deps:
        raise AssertionError("update needs no gateway")

    assert run(["update", "--json"], no_deps) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert "not installed from PyPI" in error["detail"]


@covers("docs")
def test_docs(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code, body = _run_json(
        ["docs", "--json"],
        _deps(muse, store, "e2e-audio", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert body["status"] == "ok"
    topics = {entry["topic"] for entry in body["topics"]}
    assert {"usage", "authentication", "problems"} <= topics

    code, page = _run_json(
        ["docs", "usage", "--json"],
        _deps(muse, store, "e2e-audio", _pool),
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert page["status"] == "ok"
    assert page["topic"] == "usage"
    assert page["content"].startswith("# Usage")


def _noise_deps(tmp_path: Path) -> tuple[Deps, Any]:
    """Deps whose Noise ports are in-memory fakes and whose cache is a real file."""
    from contextlib import nullcontext

    from musectl.adapters.sqlite import CacheStore
    from tests.conftest import FakeGateway
    from tests.fake_conversations import FakeConversations, message, row
    from tests.memory_history import MemoryHistory

    port = FakeConversations(
        [row(None, "Main", primary=True), row("s-2", "Two")],
        (message("m1", 4, "hi"), message("m2", 9, "there")),
    )
    store = CacheStore(tmp_path / "cache.db", "store")
    return (
        Deps(
            FakeGateway(),
            nullcontext,
            MemoryHistory(),
            conversations=port,
            session=port,
            cache=lambda: store,
        ),
        port,
    )


@covers("chat list")
def test_chat_list_over_noise_then_from_the_cache(tmp_path: Path, capsys) -> None:
    deps, port = _noise_deps(tmp_path)
    assert run(["chat", "list", "--json"], deps) == 0
    live = json.loads(capsys.readouterr().out)
    assert [c["id"] for c in live["conversations"]] == [None, "s-2"]
    seen = list(port.calls)
    assert run(["chat", "list", "--cached", "--json"], deps) == 0
    assert {c["id"] for c in json.loads(capsys.readouterr().out)["conversations"]} == {
        None,
        "s-2",
    }
    assert port.calls == seen


@covers("chat show")
def test_chat_show_over_noise_then_from_the_cache(tmp_path: Path, capsys) -> None:
    deps, port = _noise_deps(tmp_path)
    assert run(["chat", "show", "s-2", "--json"], deps) == 0
    live = json.loads(capsys.readouterr().out)
    assert live["cursor"] == {"chat_event_seq": 9, "last_message_id": "m2"}
    assert run(["chat", "show", "s-2", "--cached", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == live
    assert run(["chat", "show", "no good", "--json"], deps) == 2
    assert not any(call[0] == "transcript" and call[1] is None for call in port.calls)


@covers("chat sync")
def test_chat_sync_is_idempotent(tmp_path: Path, capsys) -> None:
    deps, _ = _noise_deps(tmp_path)
    assert run(["chat", "sync", "--json"], deps) == 0
    first = json.loads(capsys.readouterr().out)
    assert run(["chat", "sync", "--from-beginning", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == first
    assert first["messages_saved"] == 2
    assert first["cursor"]["chat_event_seq"] == 9


@covers("search")
def test_search_reads_only_the_cache(tmp_path: Path, capsys) -> None:
    deps, port = _noise_deps(tmp_path)
    assert run(["search", "there", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {"hits": [], "cached_chats": 0}
    assert run(["chat", "sync", "--json"], deps) == 0
    capsys.readouterr()
    seen = list(port.calls)
    assert run(["search", "there", "--chat", "main", "--json"], deps) == 0
    hits = json.loads(capsys.readouterr().out)["hits"]
    assert [(h["conversation_id"], h["message_id"]) for h in hits] == [(None, "m2")]
    assert port.calls == seen


@covers("search")
def test_search_live_asks_muse_and_saves_nothing(tmp_path: Path, capsys) -> None:
    deps, port = _noise_deps(tmp_path)
    port.found = [
        SearchHit("s-1", "Foxes", "m7", MessageRole.USER, None, "a fox", (), False)
    ]
    assert run(["search", "fox", "--live", "--limit", "3", "--json"], deps) == 0
    (hit,) = json.loads(capsys.readouterr().out)["hits"]
    assert (hit["conversation_id"], hit["snippet"]) == ("s-1", "a fox")
    assert port.calls == [("search", "fox", 3)]
    assert run(["search", "fox", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {"hits": [], "cached_chats": 0}


@pytest.mark.parametrize(
    "extra",
    [["--chat", "main"], ["--limit", "0"], ["--transport", "browser"]],
)
def test_search_live_refuses_before_asking(tmp_path: Path, capsys, extra) -> None:
    deps, port = _noise_deps(tmp_path)
    assert run(["search", "fox", "--live", *extra, "--json"], deps) == 2
    assert port.calls == []


@covers("chat sync")
def test_chat_sync_all_copies_every_chat(tmp_path: Path, capsys) -> None:
    deps, port = _noise_deps(tmp_path)
    assert run(["chat", "sync", "--all", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {
        "synced": 2,
        "unchanged": 0,
        "failed": 0,
        "remaining": 0,
        "messages_saved": 4,
        "stopped": False,
    }
    assert run(["chat", "show", "s-2", "--cached", "--json"], deps) == 0
    assert len(json.loads(capsys.readouterr().out)["messages"]) == 2
    calls = len(port.calls)
    assert run(["chat", "sync", "s-2", "--all", "--json"], deps) == 2
    assert len(port.calls) == calls


def test_commands_use_real_noise_gateway(tmp_path: Path, capsys, fake_hatch) -> None:
    from contextlib import nullcontext

    from musectl.adapters.noise.bootstrap import HatchBootstrap
    from musectl.adapters.noise.gateway import NoiseGateway
    from musectl.adapters.noise.secret import Secret
    from musectl.adapters.sqlite import CacheStore
    from tests.conftest import FakeGateway
    from tests.memory_history import MemoryHistory
    from tests.pacing import quiet_pacer

    fake = fake_hatch
    fake.reset()
    sid = "session-1"
    fake.routes[("POST", "/api/ping")] = lambda _: (200, b'{"ok":true}')
    fake.routes[("GET", "/api/session/list")] = lambda _: (
        200,
        json.dumps(
            {
                "ok": True,
                "result": {
                    "sessions": [
                        {
                            "session_id": sid,
                            "title": "Main",
                            "is_primary": True,
                            "is_thread": False,
                            "archived": False,
                            "pinned": False,
                            "unread_count": 0,
                        }
                    ]
                },
            }
        ).encode(),
    )
    history = b'{"ok":true,"result":{"has_more":false,"transcript_revision":"r1","chat_events":[{"message_id":"m1\\u001b]0;x\\u0007","role":"assistant","display_text":"hello","display_text_ready":true,"payload":{"chat_event_seq":7}}]}}'
    fake.routes[
        (
            "GET",
            "/chat/history?limit=20&max_bytes=4000000&transcript_mode=messages&session_id=session-1",
        )
    ] = lambda _: (200, history)
    fake.routes[
        ("GET", "/chat/history?limit=500&max_bytes=4000000&transcript_mode=messages")
    ] = lambda _: (200, history)
    fake.routes[
        (
            "GET",
            "/chat/history?limit=500&max_bytes=4000000&transcript_mode=messages&session_id=session-1",
        )
    ] = lambda _: (200, history)

    async def boot(_cookies):
        return HatchBootstrap(
            Secret("vm"),
            Secret(fake.url),
            Secret("admission"),
            None,
            "en-US",
            "account",
        )

    gateway = NoiseGateway("opaque", boot, endpoint=fake.endpoint, pacer=quiet_pacer())
    cache = CacheStore(tmp_path / "cache.db", "store")
    deps = Deps(
        FakeGateway(),
        nullcontext,
        MemoryHistory(),
        conversations=gateway,
        session=gateway,
        cache=lambda: cache,
    )
    assert run(["--transport", "noise", "auth", "status", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["transport"] == "noise"
    assert run(["--transport", "noise", "chat", "list", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["conversations"][0]["title"] == "Main"
    assert run(["--transport", "noise", "chat", "show", sid, "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["messages"][0]["text"] == "hello"
    assert run(["--transport", "noise", "chat", "show", sid], deps) == 0
    assert (
        "\x1b" not in capsys.readouterr().out
    )  # a server-sent id cannot reach the terminal raw
    assert run(["--transport", "noise", "chat", "sync", sid, "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["messages_saved"] == 1
    fake.routes[("POST", "/api/ping")] = lambda _: (503, b"unavailable")
    assert run(["auth", "status", "--json"], deps) == 0
    fallback = capsys.readouterr()
    assert fallback.err == (
        "noise transport unavailable (network: HTTP status 503 from Muse at "
        "/api/ping); using the browser\n"
    )
    assert json.loads(fallback.out)["transport"] == "browser"
    assert run(["--transport", "noise", "auth", "status", "--json"], deps) == 42
    explicit = json.loads(capsys.readouterr().out)
    assert explicit["error"]["type"].endswith("#network")


def test_debug_wire_prints_only_the_shape_of_the_traffic(
    tmp_path: Path, capsys, fake_hatch
) -> None:
    from contextlib import nullcontext

    from musectl.adapters.noise.bootstrap import HatchBootstrap
    from musectl.adapters.noise.gateway import NoiseGateway
    from musectl.adapters.noise.secret import Secret
    from musectl.adapters.sqlite import CacheStore
    from tests.conftest import FakeGateway
    from tests.memory_history import MemoryHistory
    from tests.pacing import quiet_pacer

    fake = fake_hatch
    fake.reset()
    fake.routes[("POST", "/api/ping")] = lambda _: (200, b'{"ok":true}')
    listing = {
        "ok": True,
        "result": {
            "sessions": [
                {
                    "session_id": "session-1",
                    "title": "Main",
                    "is_primary": True,
                    "is_thread": False,
                    "archived": False,
                    "pinned": False,
                    "unread_count": 0,
                }
            ]
        },
    }
    fake.routes[("GET", "/api/session/list")] = lambda _: (
        200,
        json.dumps(listing).encode(),
    )

    async def boot(_cookies):
        return HatchBootstrap(
            Secret("vm-token"),
            Secret(fake.url),
            Secret("admission-token"),
            None,
            "en-US",
            "account",
        )

    gateway = NoiseGateway("opaque", boot, endpoint=fake.endpoint, pacer=quiet_pacer())
    cache = CacheStore(tmp_path / "cache.db", "store")
    deps = Deps(
        FakeGateway(),
        nullcontext,
        MemoryHistory(),
        conversations=gateway,
        session=gateway,
        cache=lambda: cache,
    )
    assert (
        run(["--debug-wire", "--transport", "noise", "chat", "list", "--json"], deps)
        == 0
    )
    captured = capsys.readouterr()
    assert json.loads(captured.out)["conversations"][0]["title"] == "Main"
    assert "<- 200 /api/session/list" in captured.err
    assert '"sessions":[{' in captured.err
    for private in ("session-1", "Main", "vm-token", "admission-token"):
        assert private not in captured.err
    assert run(["--transport", "noise", "chat", "list", "--json"], deps) == 0
    assert capsys.readouterr().err == ""


@covers("library list", "library get", "files ls", "files get")
def test_library_and_files_commands_use_local_ports(tmp_path: Path, capsys) -> None:
    from musectl.adapters.output import FolderOutput
    from musectl.domain.library import LibraryView
    from tests.conftest import FakeGateway
    from tests.fake_library import FakeLibrary, item
    from tests.memory_history import MemoryHistory

    workspace_item = item("workspace/a.png", view=LibraryView.IMAGES)
    port = FakeLibrary([workspace_item], {"workspace/a.png": b"png"})
    deps = Deps(
        FakeGateway(),
        lambda: FileLock(tmp_path / "lock"),
        MemoryHistory(),
        library=port,
        folder=lambda path, overwrite: FolderOutput(path, overwrite),
    )
    assert run(["library", "list", "--json"], deps) == 0
    listed = json.loads(capsys.readouterr().out)
    assert set(listed["items"][0]) == {
        "id",
        "view",
        "title",
        "created_at",
        "size",
        "mime_type",
        "conversation_id",
        "path",
    }
    assert listed["items"][0]["path"] == "workspace/a.png"
    assert port.sessions == 1
    assert (
        run(
            [
                "library",
                "get",
                "workspace/a.png",
                "-o",
                str(tmp_path / "library"),
                "--json",
            ],
            deps,
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["saved"]
    assert port.sessions == 2
    assert run(["files", "ls", "workspace", "--json"], deps) == 0
    files_listing = json.loads(capsys.readouterr().out)
    assert set(files_listing["files"][0]) == {
        "path",
        "kind",
        "size",
        "modified_at",
        "read_only",
    }
    assert files_listing["files"][0]["path"] == "workspace/a.png"
    assert (
        run(
            [
                "files",
                "get",
                "workspace/a.png",
                "-o",
                str(tmp_path / "files"),
                "--json",
            ],
            deps,
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["saved"]
    assert port.sessions == 3


@covers("chat media")
def test_chat_media_lists_recorded_media_without_downloading(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from contextlib import asynccontextmanager
    from datetime import UTC, datetime

    from musectl.adapters.output import FolderOutput
    from musectl.application.ports import LibraryPort
    from musectl.domain.conversation import MediaLink, Message, MessageRole
    from tests.conftest import FakeGateway
    from tests.fake_conversations import FakeConversations
    from tests.memory_history import MemoryHistory

    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    transcript = (
        Message(
            "m1",
            MessageRole.ASSISTANT,
            "",
            (MediaLink("image", "workspace/a.png"),),
            stamp,
        ),
    )
    chat = FakeConversations(messages=transcript)

    class Library:
        reads = 0

        @asynccontextmanager
        async def session(self):
            yield self

        async def read_bytes(self, ref, max_bytes):
            self.reads += 1
            return b"image"

    library = Library()
    deps = Deps(
        FakeGateway(),
        lambda: FileLock(tmp_path / "lock"),
        MemoryHistory(),
        conversations=chat,
        library=cast(LibraryPort, library),
        folder=lambda path, overwrite: FolderOutput(path, overwrite),
    )
    code = run(["chat", "media", "--list", "--json"], deps)
    body = json.loads(capsys.readouterr().out)
    assert code == 0
    assert body["media"][0]["name"] == "a.png"
    assert library.reads == 0


@covers("voice list")
def test_voice_list_saves_the_catalog_and_refresh_reports_changes(
    tmp_path: Path, capsys
) -> None:
    from contextlib import nullcontext

    from musectl.adapters.voice_store import JsonVoiceStore
    from musectl.domain.voice import Voice
    from tests.conftest import FakeGateway
    from tests.memory_history import MemoryHistory

    aria = Voice("avocado_v2:a", "Aria", "Feminine", "British", "Warm", "bright")
    helio = Voice("avocado_v2:h", "Helio", "Masculine", "American", "Dramatic", "deep")

    class Port:
        def __init__(self) -> None:
            self.calls = 0
            self.catalog: tuple[Voice, ...] = (aria,)

        async def voices(self):
            self.calls += 1
            return self.catalog

    port, store = Port(), JsonVoiceStore(tmp_path / "voices.json")
    deps = Deps(
        FakeGateway(),
        nullcontext,
        MemoryHistory(),
        voices=port,
        voice_store=lambda: store,
    )

    def listed(*argv: str) -> tuple[int, dict]:
        code = run(["voice", "list", *argv, "--json"], lambda: deps)
        out = capsys.readouterr().out
        return code, json.loads(out) if code == 0 else {}

    code, first = listed()
    assert (code, port.calls, first["refreshed"], first["changes"]) == (
        0,
        1,
        True,
        None,
    )
    code, again = listed("--gender", "F")
    assert (code, port.calls, again["refreshed"], again["matched"]) == (0, 1, False, 1)

    port.catalog = (aria, helio)
    code, refreshed = listed("--refresh")
    assert (code, port.calls) == (0, 2)
    assert [v["name"] for v in refreshed["changes"]["added"]] == ["Helio"]
    assert refreshed["catalog"] == 2

    for refused in (["--gender", "x"], ["--limit", "0"], ["--search", " "]):
        assert run(["voice", "list", *refused, "--json"], lambda: deps) == 2
        capsys.readouterr()
    assert (
        run(["--transport", "browser", "voice", "list", "--refresh"], lambda: deps) == 2
    )
    assert port.calls == 2


@covers("voice custom create", "voice custom list", "voice custom delete")
def test_a_custom_voice_is_created_listed_and_deleted_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    from datetime import UTC, datetime

    from musectl.adapters.voice_store import JsonVoiceStore
    from musectl.domain.voice import Voice, VoiceCatalog

    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))

    def custom(*argv: str) -> tuple[int, Any]:
        code = run(["voice", "custom", *argv, "--json"], lambda: pytest.fail("offline"))
        return code, json.loads(capsys.readouterr().out)

    marcus = ("create", "Marcus", "--voice", "Helio", "--speed", "70")
    code, body = custom(*marcus, "--style", "deep, calm")
    assert code == 2
    assert "run `musectl voice list` first" in body["error"]["detail"]

    helio = Voice("avocado_v2:h", "Helio", "Masculine", "American", "Dramatic", "deep")
    catalog = VoiceCatalog(datetime(2026, 12, 23, tzinfo=UTC), (helio,))
    JsonVoiceStore(tmp_path / "voices.json").save(catalog)
    assert custom("list") == (0, {"voices": []})
    entry = {"name": "Marcus", "voice": "Helio", "speed": 70, "style": "deep, calm"}
    assert custom(*marcus, "--style", "deep, calm") == (0, {"status": "ok", **entry})
    assert custom("list") == (0, {"voices": [entry]})

    again = ("create", "marcus", "--voice", "Helio")
    code, body = custom(*again)
    assert code == 2
    assert "--replace" in body["error"]["detail"]
    for refused in (
        ("create", "HELIO", "--voice", "Helio"),
        ("create", "Deep", "--voice", "Marcus"),
        ("create", "Deep", "--voice", "helio"),
        ("create", "Deep", "--voice", "Helio", "--speed", "0"),
        ("create", "Deep", "--voice", "Helio", "--style", 'a" --speed 5'),
        ("delete", "Nobody"),
    ):
        assert custom(*refused)[0] == 2
    assert custom("list") == (0, {"voices": [entry]})

    assert custom(*again, "--replace")[0] == 0
    assert run(["voice", "custom", "list"], lambda: pytest.fail("offline")) == 0
    assert capsys.readouterr().out == "marcus  [Helio, speed 100]\n"
    assert custom("delete", "MARCUS")[0] == 0
    assert custom("list") == (0, {"voices": []})

    (tmp_path / "custom-voices.json").write_text("{", encoding="utf-8")
    assert custom(*again)[0] == custom("list")[0] == custom("delete", "marcus")[0] == 2
    assert (tmp_path / "custom-voices.json").read_text(encoding="utf-8") == "{"


@covers("chat send")
def test_chat_send_end_to_end_json_plain_media_and_lock(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deps = _deps(muse, store, "textonly&reply=Auto+picks+a+voice.", _pool)
    code, body = _run_json(
        ["chat", "send", "What does Auto voice mean?", "--chat", "new", "--json"],
        deps,
        capsys,
        monkeypatch,
        _pool,
    )
    assert code == 0
    assert body["status"] == "ok"
    assert body["reply"] == "Auto picks a voice."
    assert body["chat"] == "side-1"
    assert body["media"] is False
    assert isinstance(body["elapsed_seconds"], float)
    assert muse.submissions == 1
    assert deps.history.runs(10, False) == []

    monkeypatch.setattr(asyncio, "run", _pool.loop.run_until_complete)
    monkeypatch.setattr(navigation, "async_playwright", _pool.driver)
    assert run(["chat", "send", "Say hi"], _deps(muse, store, "audio", _pool)) == 0
    captured = capsys.readouterr()
    assert captured.out == "Here is your audio:\n"
    assert len(captured.err.strip().splitlines()) == 1
    assert "media" in captured.err.lower()

    with FileLock(store.lock_path):
        code, body = _run_json(
            ["chat", "send", "Blocked", "--json"], deps, capsys, monkeypatch, _pool
        )
    assert code == 11
    assert body["error"]["type"].endswith("#busy")
    assert muse.submissions == 2


@covers("chat send")
@pytest.mark.parametrize(
    "text",
    ["One.\n\n\nTwo.", "\n  Indented.  \n", "\tA\tB\t"],
    ids=["blank-lines", "outer-spaces", "tabs"],
)
def test_chat_send_finds_its_message_whatever_its_spacing(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    text: str,
) -> None:
    deps = _deps(muse, store, "textonly&reply=Ok.", _pool)
    argv = ["chat", "send", text, "--json"]
    code, body = _run_json(argv, deps, capsys, monkeypatch, _pool)
    assert code == 0, body
    assert body["reply"] == "Ok."
    assert muse.submissions == 1
    assert muse.prompts == [text]


@covers("chat send")
def test_chat_send_submits_a_text_of_several_lines_once(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    script = tmp_path / "message.txt"
    script.write_bytes("Café?\r\nSecond line.\r\n".encode())
    argv = ["chat", "send", "--text-file", str(script), "--json"]
    deps = _deps(muse, store, "textonly&reply=Ok.", _pool)
    code, body = _run_json(argv, deps, capsys, monkeypatch, _pool)
    assert code == 0, body
    assert body["reply"] == "Ok."
    assert muse.submissions == 1
    assert muse.prompts == ["Café?\nSecond line."]


@covers("voice tts")
def test_voice_tts_speaks_the_text_piped_to_it(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    piped = io.TextIOWrapper(io.BytesIO("Un café.\r\n".encode()), encoding="cp1252")
    monkeypatch.setattr(sys, "stdin", piped)
    argv = ["voice", "tts", "--text-file", "-", "--voice", "Calming Shawl"]
    argv += ["--out-dir", str(tmp_path), "--json"]
    deps = _deps(muse, store, "e2e-audio", _pool)
    code, body = _run_json(argv, deps, capsys, monkeypatch, _pool)
    assert code == 0, body
    assert muse.submissions == 1
    assert "Un café." in muse.prompts[0]
    assert deps.history.runs(10, False)[0].prompt == "Un café."


@covers("voice tts", "image t2i", "video t2v")
def test_cli_spend_guards_refuse_before_sending_against_local_page(
    muse, _pool, store, tmp_path, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(E2EGateway, "accept_timeout_s", 0.5)
    prompt = "Hello there."
    argv = [
        "voice",
        "tts",
        prompt,
        "--voice",
        "Calming Shawl",
        "--out-dir",
        str(tmp_path),
        "--json",
    ]
    # 1. No-spend refuses before starting a browser or submitting.
    monkeypatch.setenv("MUSECTL_NO_SPEND", "YES")
    code, body = _run_json(
        argv, _deps(muse, store, "e2e-audio", _pool), capsys, monkeypatch, _pool
    )
    assert (code, muse.submissions) == (2, 0)
    assert body["error"]["type"].endswith("#spend-limit")
    monkeypatch.delenv("MUSECTL_NO_SPEND")

    # 2. An uncertain failure blocks a resend until --repeat is passed.
    deps_fail = _deps(muse, store, "e2e-audio&conflict=transient", _pool)
    code, body = _run_json(argv, deps_fail, capsys, monkeypatch, _pool)
    assert (code, muse.submissions) == (44, 1)

    deps_ok = _deps(muse, store, "e2e-audio", _pool)
    code, body = _run_json(argv, deps_ok, capsys, monkeypatch, _pool)
    assert (code, muse.submissions) == (2, 1)
    assert body["error"]["type"].endswith("#duplicate-prompt")
    assert "musectl history show 1" in body["error"]["detail"]

    code, body = _run_json([*argv, "--repeat"], deps_ok, capsys, monkeypatch, _pool)
    assert (code, muse.submissions) == (0, 2)

    # 3. Spend cap of 2 refuses the third run in 24 hours before sending.
    monkeypatch.setenv("MUSECTL_MAX_GENERATIONS", "2")
    code, body = _run_json(
        [
            "voice",
            "tts",
            "A different prompt.",
            "--voice",
            "Calming Shawl",
            "--out-dir",
            str(tmp_path),
            "--json",
        ],
        deps_ok,
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, muse.submissions) == (2, 2)
    assert body["error"]["type"].endswith("#spend-limit")


class RecordingGateway(E2EGateway):
    """Keeps what the page saw clicked and changed, read before the page closes."""

    events: list[list[str]]

    @asynccontextmanager
    async def _page(self) -> AsyncGenerator[Page]:
        async with super()._page() as page:
            try:
                yield page
            finally:
                self.events = await page.evaluate("window.events")


def _settings(muse, store, pool, query: str = "") -> tuple[RecordingGateway, Deps]:
    gateway = RecordingGateway(store, muse.url("settings") + query, pool.browser)
    return gateway, replace(
        _deps(muse, store, "settings", pool), gateway=cast(Any, gateway)
    )


SETTINGS_BODY = {
    "theme": "Blue",
    "browser": {
        "other_devices": "Off",
        "visit_websites": "Custom, Allow",
        "saved_credentials": "Ask",
        "download_files": "Allow",
        "upload_files": "Ask",
        "background_sync": "On",
    },
    "connectors_permission": "always_ask",
    "web_access_permission": "auto_allow",
    "improve_models": False,
    "voice": "Calming Shawl",
    "live_avatar": True,
    "unread": [],
}


@covers("settings show")
def test_settings_show_reads_every_section_and_clicks_only_navigation(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, deps = _settings(muse, store, _pool)
    deps = replace(deps, lock=lambda: pytest.fail("settings show took the lock"))
    code, body = _run_json(
        ["settings", "show", "--json"], deps, capsys, monkeypatch, _pool
    )
    assert (code, body) == (0, SETTINGS_BODY)
    assert gateway.events == [
        ["click", name]
        for name in (
            "S",
            "Settings",
            "General",
            "Browser",
            "Permissions",
            "Data controls",
            "Voice and avatar",
        )
    ]
    assert muse.submissions == 0


@covers("settings show")
@pytest.mark.parametrize(
    ("query", "unread"),
    [
        ("&odd=1", ["theme"]),
        (
            "&missing=Permissions",
            ["connectors_permission", "web_access_permission"],
        ),
    ],
    ids=["unknown-value", "missing-section"],
)
def test_settings_show_names_what_it_could_not_read(
    query: str,
    unread: list[str],
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, deps = _settings(muse, store, _pool, query)
    code, body = _run_json(
        ["settings", "show", "--json"], deps, capsys, monkeypatch, _pool
    )
    assert (code, body["unread"]) == (0, unread)
    assert all(body[name] is None for name in unread)


@covers("settings show")
def test_settings_show_waits_for_a_late_section(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, deps = _settings(muse, store, _pool, "&late=General")
    result = _run_json(["settings", "show", "--json"], deps, capsys, monkeypatch, _pool)
    assert result == (0, SETTINGS_BODY)


@covers("settings show")
@pytest.mark.parametrize(
    "query", ["&signout=General", "&signout=Permissions", "&vanish=Permissions"]
)
def test_settings_show_reports_a_session_that_ends_while_it_reads(
    query: str,
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, deps = _settings(muse, store, _pool, query)
    started = time.monotonic()
    code, body = _run_json(
        ["settings", "show", "--json"], deps, capsys, monkeypatch, _pool
    )
    assert (code, body["error"]["type"].partition("#")[2]) == (3, "not-logged-in")
    # At the first section that fails, not once the limit of all sections is over.
    assert time.monotonic() - started < gateway.sections_timeout_s / 2


@covers("settings set")
@pytest.mark.parametrize(
    ("name", "text", "old", "new"),
    [
        ("theme", "match my avatar", "Blue", "Match my avatar"),
        ("live_avatar", "off", True, False),
        ("connectors_permission", "auto_allow", "always_ask", "auto_allow"),
        ("web_access_permission", "always_ask", "auto_allow", "always_ask"),
        ("browser.upload_files", "deny", "Ask", "Deny"),
        ("voice", "Aria", "Calming Shawl", "Aria"),
    ],
)
def test_settings_set_changes_one_setting_and_reads_it_back(
    name: str,
    text: str,
    old: object,
    new: object,
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = dict(muse.settings)
    _, deps = _settings(muse, store, _pool)
    code, body = _run_json(
        ["settings", "set", name, text, "--json"], deps, capsys, monkeypatch, _pool
    )
    assert (code, body) == (
        0,
        {"name": name, "old": old, "new": new, "changed": True},
    )
    assert muse.setting_changes == [[name, new]]
    assert muse.settings == {**before, name: new}
    assert muse.submissions == 0


@covers("settings set")
def test_settings_set_clicks_nothing_when_the_value_is_already_set(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, deps = _settings(muse, store, _pool)
    code, body = _run_json(
        ["settings", "set", "live_avatar", "on", "--json"],
        deps,
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, body["changed"]) == (0, False)
    assert gateway.events == [
        ["click", name] for name in ("S", "Settings", "Voice and avatar")
    ]


@covers("settings set")
def test_settings_set_that_muse_does_not_save_is_unconfirmed_and_not_repeated(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, deps = _settings(muse, store, _pool, "&unsaved=1")
    code, body = _run_json(
        ["settings", "set", "live_avatar", "off", "--json"],
        deps,
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, body["error"]["type"].partition("#")[2]) == (44, "write-unconfirmed")
    clicks = [name for kind, name in gateway.events if kind == "click"]
    assert clicks == [
        "S",
        "Settings",
        "Voice and avatar",
        "o",
    ]


@covers("settings set")
@pytest.mark.parametrize(
    "failure",
    [not_logged_in("the session ended"), PlaywrightError("crashed"), TimeoutError()],
    ids=["signed-out", "crash", "timeout"],
)
def test_settings_set_is_unconfirmed_when_the_value_cannot_be_read_back(
    failure: Exception,
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, deps = _settings(muse, store, _pool)

    open_chat, opened = gateway._open_chat, 0

    async def ends_after_the_first(page: Any) -> None:
        nonlocal opened
        opened += 1
        if opened > 1:
            raise failure
        await open_chat(page)

    monkeypatch.setattr(gateway, "_open_chat", ends_after_the_first)
    code, body = _run_json(
        ["settings", "set", "live_avatar", "off", "--json"],
        deps,
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, body["error"]["type"].partition("#")[2]) == (44, "write-unconfirmed")


@covers("settings set")
def test_settings_set_changes_nothing_when_the_present_value_is_unknown(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    muse.settings["connectors_permission"] = "none"
    gateway, deps = _settings(muse, store, _pool)
    code, body = _run_json(
        ["settings", "set", "connectors_permission", "always_ask", "--json"],
        deps,
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, body["error"]["type"].partition("#")[2]) == (43, "page-changed")
    assert "nothing changed" in body["error"]["detail"]
    assert [kind for kind, _ in gateway.events if kind == "change"] == []


@covers("settings set")
def test_settings_set_does_not_flip_a_switch_that_already_moved(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, deps = _settings(muse, store, _pool)
    read = gateway._read_setting

    async def moved_after_the_read(page: Any, change: Any) -> Any:
        old = await read(page, change)
        await page.evaluate(
            "document.querySelector('[role=switch]').setAttribute('aria-checked', 'false')"
        )
        return old

    monkeypatch.setattr(gateway, "_read_setting", moved_after_the_read)
    code, _ = _run_json(
        ["settings", "set", "live_avatar", "off", "--json"],
        deps,
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, muse.setting_changes) == (43, [])


@covers("settings set")
@pytest.mark.parametrize("query", ["&odd=1", "&twice=1"])
def test_settings_set_changes_nothing_on_a_page_it_does_not_know(
    query: str,
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gateway, deps = _settings(muse, store, _pool, query)
    code, body = _run_json(
        ["settings", "set", "theme", "Match my avatar", "--json"],
        deps,
        capsys,
        monkeypatch,
        _pool,
    )
    assert (code, body["error"]["type"].partition("#")[2]) == (43, "page-changed")
    assert [kind for kind, _ in gateway.events if kind == "change"] == []
    assert muse.setting_changes == []


@covers("settings set")
@pytest.mark.parametrize(
    ("voice", "query", "code", "problem"),
    [
        ("Ari", "", 2, "invalid-input"),
        ("Aria", "&twice=1", 43, "page-changed"),
        ("Aria", "&nopicker=1", 43, "page-changed"),
    ],
    ids=["part-of-a-name", "two-with-the-name", "no-picker"],
)
def test_settings_set_voice_changes_nothing_without_one_exact_match(
    voice: str,
    query: str,
    code: int,
    problem: str,
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, deps = _settings(muse, store, _pool, query)
    result, body = _run_json(
        ["settings", "set", "voice", voice, "--json"], deps, capsys, monkeypatch, _pool
    )
    assert (result, body["error"]["type"].partition("#")[2]) == (code, problem)
    assert "nothing changed" in body["error"]["detail"]
    assert muse.setting_changes == []


@covers("settings show")
@pytest.mark.parametrize(
    ("query", "clicked"), [("&es=1", "Ajustes"), ("&bare=1", "General")]
)
def test_settings_show_without_one_known_value_is_page_changed(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    query: str,
    clicked: str,
) -> None:
    gateway, deps = _settings(muse, store, _pool, query)
    code, body = _run_json(
        ["settings", "show", "--json"], deps, capsys, monkeypatch, _pool
    )
    assert body["error"]["type"].endswith("#page-changed")
    assert code == body["error"]["exit_code"]
    assert ["click", clicked] in gateway.events


@pytest.fixture
def account_deps(fake_hatch) -> tuple[Deps, Any]:
    """The real Noise gateway on a local server that holds invented account data."""
    from contextlib import nullcontext

    from musectl.account import AccountReader
    from musectl.adapters.noise.bootstrap import HatchBootstrap
    from musectl.adapters.noise.gateway import NoiseGateway
    from musectl.adapters.noise.secret import Secret
    from tests.conftest import FakeGateway
    from tests.memory_history import MemoryHistory
    from tests.pacing import quiet_pacer

    shed = {
        "id": "shed",
        "name": "Garden shed",
        "state": "connected",
        "needs_reauth": True,
        "supports_multiple_accounts": True,
    }
    kiln = {"id": "kiln", "name": "Kiln", "supports_multiple_accounts": False}
    replies: dict[str, object] = {
        "/goals": {
            "goals": [
                {
                    "goal_id": "goal a",
                    "title": "Plant\n\u202ea \x1b[31mhedge",
                    "status": "active",
                    "summary": "Half done",
                }
            ],
            "pagination": {"has_next_page": False},
        },
        "/goals/goal%20a": {
            "goal": {
                "goal_id": "goal a",
                "title": "Plant a hedge",
                "summary": "s" * 900 + " end",
                "description": "Dig.\n" + "d" * 20_000 + " end",
            }
        },
        "/tasks": {
            "schedules": [
                {
                    "id": "frost",
                    "title": "Frost check",
                    "enabled": True,
                    "next_run_at_utc": 1_800_000_000,
                    "cadence": {"kind": "daily", "time": "09:00"},
                    "timezone": "Europe/Oslo",
                },
                {
                    "id": "water",
                    "cadence": {"kind": "interval", "interval_seconds": 3600},
                },
                {"id": "moon", "cadence": {"kind": "lunar", "phase": "full"}},
            ]
        },
        "/tasks/runs?limit=20": {
            "runs": [{"run_id": "r2"}, {"run_id": "r1", "job_id": "frost"}]
        },
        "/tasks/runs?limit=5&job_id=frost": {
            "runs": [{"run_id": "r1", "job_id": "frost", "status": "failed"}]
        },
        "/connectors": {"connectors": [shed, kiln]},
        "/connectors/shed": shed,
        "/connectors/shed/accounts": {
            "accounts": [
                {
                    "account_id": "north",
                    "display_name": "North bed",
                    "connected": True,
                    "needs_reauth": False,
                },
                {"account_id": "south", "connected": False, "needs_reauth": True},
            ]
        },
        "/connectors/kiln": kiln,
    }
    fake = fake_hatch
    fake.reset()
    for path, reply in replies.items():
        body = json.dumps({"ok": True, "result": reply}).encode()
        fake.routes[("GET", path)] = lambda _, body=body: (200, body)
    fake.routes[("GET", "/goals/gone")] = lambda _: (404, b"{}")

    async def boot(_cookies: str) -> HatchBootstrap:
        return HatchBootstrap(
            Secret("vm"),
            Secret(fake.url),
            Secret("admission"),
            None,
            "en-US",
            "account",
        )

    gateway = NoiseGateway("opaque", boot, endpoint=fake.endpoint, pacer=quiet_pacer())
    deps = Deps(
        FakeGateway(), nullcontext, MemoryHistory(), account=AccountReader(gateway)
    )
    return deps, fake


@covers("approvals list")
def test_approvals_list_reads_once_and_prints_what_waits(account_deps, capsys) -> None:
    deps, fake = account_deps
    waiting = {
        "approval_id": "a1",
        "status": "pending",
        "display": {"summary_title": "Send a mail"},
        "payload": {"private_name": "private value"},
    }
    reply = {"ok": True, "result": {"pending_approvals": [waiting]}}
    fake.routes[("GET", "/approvals")] = lambda _: (200, json.dumps(reply).encode())
    assert run(["--debug-wire", "approvals", "list"], deps) == 0
    out, err = capsys.readouterr()
    assert out == "a1 - Send a mail -\n"
    assert "private" not in out + err
    assert [(r.verb, r.path, r.body) for r in fake.received] == [
        ("GET", "/approvals", b"")
    ]


@covers("approvals list")
def test_approvals_list_says_when_the_account_has_none(account_deps, capsys) -> None:
    deps, fake = account_deps
    fake.routes[("GET", "/approvals")] = lambda _: (501, b"{}")
    assert run(["approvals", "list"], deps) == 2
    err = capsys.readouterr().err
    assert "HTTP status 501" in err
    assert "the account may not have this feature" in err


@covers("goals list")
def test_goals_list_prints_clean_text_and_json(account_deps, capsys) -> None:
    deps, fake = account_deps
    assert run(["goals", "list"], deps) == 0
    assert capsys.readouterr().out == "goal a active Plant a hedge Half done\n"
    assert run(["goals", "list", "--json"], deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["truncated"] is False
    (goal,) = body["goals"]
    assert goal == {
        "id": "goal a",
        "title": "Plant\na hedge",
        "status": "active",
        "summary": "Half done",
        "description": None,
        "last_activity_at": None,
    }
    assert [(r.verb, r.path) for r in fake.received] == [("GET", "/goals")] * 2


@covers("goals list")
def test_goals_list_says_when_muse_holds_more(account_deps, capsys) -> None:
    deps, fake = account_deps
    more = {"goals": [{"goal_id": "one"}], "pagination": {"has_next_page": True}}
    body = json.dumps({"ok": True, "result": more}).encode()
    fake.routes[("GET", "/goals")] = lambda _: (200, body)
    assert run(["goals", "list"], deps) == 0
    assert capsys.readouterr().out == "one - - -\nMuse has more goals than this list.\n"
    assert run(["goals", "list", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["truncated"] is True


@covers("goals show")
def test_goals_show_reads_one_goal(account_deps, capsys) -> None:
    deps, fake = account_deps
    assert run(["goals", "show", "goal a", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["title"] == "Plant a hedge"
    assert run(["goals", "show", "goal a"], deps) == 0
    text = capsys.readouterr().out
    assert "title: Plant a hedge\nstatus: -\n" in text
    assert f"summary: {'s' * 900} end\n" in text
    assert f"description: Dig. {'d' * 20_000} end\n" in text
    assert {r.path for r in fake.received} == {"/goals/goal%20a"}
    assert run(["goals", "show", "gone", "--json"], deps) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#not-found")


@covers("goals show", "connectors show")
@pytest.mark.parametrize("group", ["goals", "connectors"])
def test_an_id_that_muse_does_not_accept_is_not_found(
    account_deps, capsys, group
) -> None:
    deps, fake = account_deps
    fake.routes[("GET", f"/{group}/shor")] = lambda _: (400, b"{}")
    assert run([group, "show", "shor", "--json"], deps) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#not-found")
    assert error["detail"] == "Muse does not accept this id (HTTP status 400)"
    assert "`list` command" in error["remediation"]


@covers("goals show")
@pytest.mark.parametrize(
    ("status", "slug"),
    [(401, "not-logged-in"), (422, "protocol-changed"), (500, "network")],
)
def test_goals_show_keeps_the_meaning_of_another_status(
    account_deps, capsys, status, slug
) -> None:
    deps, fake = account_deps
    fake.routes[("GET", "/goals/shor")] = lambda _: (status, b"{}")
    assert run(["goals", "show", "shor", "--json"], deps) != 0
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith(f"#{slug}")


@covers("goals list")
def test_a_refused_list_is_a_changed_protocol(account_deps, capsys) -> None:
    deps, fake = account_deps
    fake.routes[("GET", "/goals")] = lambda _: (400, b"{}")
    assert run(["goals", "list", "--json"], deps) == 43
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#protocol-changed")


@covers("tasks list")
def test_tasks_list(account_deps, capsys) -> None:
    deps, _ = account_deps
    assert run(["tasks", "list"], deps) == 0
    assert capsys.readouterr().out == (
        "frost enabled 2027-01-15T08:00:00+00:00 daily 09:00 Europe/Oslo Frost check\n"
        "water - - every 3600 s - -\n"
        "moon - - lunar - -\n"
    )
    assert run(["tasks", "list", "--json"], deps) == 0
    task, _, moon = json.loads(capsys.readouterr().out)["tasks"]
    assert task["cadence"] == {
        "kind": "daily",
        "interval_seconds": None,
        "time": "09:00",
    }
    assert moon["cadence"]["kind"] == "lunar"
    assert task["timezone"] == "Europe/Oslo"
    assert task["next_run_at"] == "2027-01-15T08:00:00+00:00"
    assert (task["enabled"], task["pausable"]) == (True, None)


@covers("tasks runs")
def test_tasks_runs_of_every_task_or_one(account_deps, capsys) -> None:
    deps, fake = account_deps
    assert run(["tasks", "runs", "--json"], deps) == 0
    runs = json.loads(capsys.readouterr().out)["runs"]
    assert [r["id"] for r in runs] == ["r2", "r1"]
    assert run(["tasks", "runs", "--task", "frost", "--limit", "5"], deps) == 0
    assert capsys.readouterr().out == "r1 failed - frost -\n"
    sent = len(fake.received)
    assert run(["tasks", "runs", "--limit", "0"], deps) == 2
    assert len(fake.received) == sent


def _changeable_task(fake, listed: list[bool], id: str = "frost ?a") -> None:
    """The task ``id``; each POST appends the next state to ``listed``."""

    def tasks(_: object) -> tuple[int, bytes]:
        schedules = [{"id": id, "title": "Frost check", "enabled": listed[-1]}]
        reply = {"ok": True, "result": {"schedules": schedules}}
        return 200, json.dumps(reply).encode()

    def change(enabled: bool) -> Any:
        def reply(_: object) -> tuple[int, bytes]:
            listed.append(enabled)
            return 200, b"not JSON"

        return reply

    fake.routes[("GET", "/tasks")] = tasks
    fake.routes[("POST", "/api/tasks/frost%20%3Fa/pause")] = change(False)
    fake.routes[("POST", "/api/tasks/frost%20%3Fa/resume")] = change(True)


@covers("tasks pause", "tasks resume")
@pytest.mark.parametrize(("verb", "enabled"), [("pause", False), ("resume", True)])
def test_tasks_pause_and_resume_send_one_change_and_read_it_back(
    account_deps, capsys, verb, enabled
) -> None:
    deps, fake = account_deps
    listed = [not enabled]
    _changeable_task(fake, listed)
    argv = ["tasks", verb, "frost ?a", "--yes", "--json"]
    assert run(argv, deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert (body["task"]["id"], body["task"]["enabled"]) == ("frost ?a", enabled)
    assert body["changed"] is True
    path = f"/api/tasks/frost%20%3Fa/{verb}"
    assert [(r.verb, r.path, r.body) for r in fake.received] == [
        ("GET", "/tasks", b""),
        ("POST", path, b""),
        ("GET", "/tasks", b""),
    ]
    assert run(argv, deps) == 0  # the same command again changes nothing
    assert json.loads(capsys.readouterr().out)["changed"] is False
    assert [r.verb for r in fake.received] == ["GET", "POST", "GET", "GET"]


@covers("tasks pause")
@pytest.mark.parametrize(
    ("status", "applied", "code"),
    [(404, False, 44), (200, False, 44), (500, True, 0), (503, True, 0)],
)
def test_tasks_pause_trusts_the_read_back_and_not_the_reply(
    account_deps, capsys, status, applied, code
) -> None:
    deps, fake = account_deps
    listed = [True]
    _changeable_task(fake, listed)

    def reply(_: object) -> tuple[int, bytes]:
        listed.append(not applied)
        return status, b"{}"

    fake.routes[("POST", "/api/tasks/frost%20%3Fa/pause")] = reply
    assert run(["tasks", "pause", "frost ?a", "--yes", "--json"], deps) == code
    body = json.loads(capsys.readouterr().out)
    if code:
        assert body["error"]["type"].endswith("#write-unconfirmed")
        assert (f"HTTP status {status}" in body["error"]["detail"]) is (status != 200)
    assert [r.verb for r in fake.received] == ["GET", "POST", "GET"]


@pytest.fixture
def side_chat(account_deps, tmp_path):
    """The real gateway and cache; ``listed`` empties when the local server deletes the chat."""
    from dataclasses import replace

    from musectl.adapters.sqlite import CacheStore

    deps, fake = account_deps
    assert deps.account is not None
    listed = ["s-side"]

    def sessions(_: object) -> tuple[int, bytes]:
        rows = [
            {
                "session_id": name,
                "title": name,
                "updated_at_ms": 1_767_225_600_000,
                "is_primary": name == "s-main",
                "is_thread": name != "s-main",
                "archived": False,
                "pinned": False,
                "unread_count": 0,
            }
            for name in ["s-main", *listed]
        ]
        return 200, json.dumps({"ok": True, "result": {"sessions": rows}}).encode()

    fake.routes[("GET", "/api/session/list")] = sessions
    store = CacheStore(tmp_path / "cache.db", "store")
    noise: Any = deps.account
    gateway = noise._source
    deps = replace(
        deps, conversations=gateway, chat_delete=gateway, cache=lambda: store
    )
    return deps, fake, listed


@covers("chat delete")
def test_chat_delete_sends_one_deletion_and_removes_the_copy(side_chat, capsys) -> None:
    deps, fake, listed = side_chat

    def delete(_: object) -> tuple[int, bytes]:
        listed.clear()
        return 200, b'{"ok":true}'

    fake.routes[("POST", "/session/delete")] = delete
    assert run(["chat", "list", "--json"], deps) == 0  # stores the title
    capsys.readouterr()
    fake.received.clear()
    argv = ["chat", "delete", "s-side", "--yes", "--json"]
    assert run(argv, deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert (body["deleted"], body["local_copy"]) == (True, "removed")
    assert [(r.verb, r.path) for r in fake.received] == [
        ("GET", "/api/session/list"),
        ("GET", "/api/session/list"),
        ("POST", "/session/delete"),
        ("GET", "/api/session/list"),
    ]
    assert run(["chat", "list", "--cached", "--json"], deps) == 0
    assert "s-side" not in capsys.readouterr().out
    assert run(argv, deps) == 2  # neither Muse nor the cache has it now
    assert json.loads(capsys.readouterr().out)["error"]["type"].endswith("#not-found")


@covers("chat delete")
@pytest.mark.parametrize(
    ("status", "reply", "code"),
    [
        (200, b'{"ok":false,"error":{"code":"conflict"}}', 11),
        (409, b'{"ok":false,"error":{"code":"conflict"}}', 11),
        (200, b'{"ok":true}', 44),
        (500, b"", 44),
    ],
)
def test_chat_delete_never_claims_a_chat_that_is_still_listed(
    side_chat, capsys, status, reply, code
) -> None:
    deps, fake, _ = side_chat
    fake.routes[("POST", "/session/delete")] = lambda _: (status, reply)
    assert run(["chat", "delete", "s-side", "--yes"], deps) == code
    assert [r.verb for r in fake.received].count("POST") == 1


@covers("connectors list")
def test_connectors_list_all_or_connected(account_deps, capsys) -> None:
    deps, _ = account_deps
    assert run(["connectors", "list"], deps) == 0
    assert capsys.readouterr().out == (
        "shed connected Garden shed needs sign-in\nkiln - Kiln\n"
    )
    assert run(["connectors", "list", "--connected", "--json"], deps) == 0
    (only,) = json.loads(capsys.readouterr().out)["connectors"]
    assert only["id"] == "shed"


@covers("connectors show")
def test_connectors_show_with_and_without_accounts(account_deps, capsys) -> None:
    deps, fake = account_deps
    assert run(["connectors", "show", "shed", "--json"], deps) == 0
    shed = json.loads(capsys.readouterr().out)
    assert shed["accounts"][0] == {
        "id": "north",
        "name": "North bed",
        "connected": True,
        "needs_reauth": False,
    }
    assert shed["accounts_unreadable"] is False
    assert run(["connectors", "show", "shed"], deps) == 0
    text = capsys.readouterr().out
    assert "needs_reauth: yes\n" in text
    assert text.endswith(
        "accounts: north North bed connected, south - not connected needs sign-in\n"
    )
    assert run(["connectors", "show", "kiln", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["accounts"] is None
    assert "/connectors/kiln/accounts" not in {r.path for r in fake.received}


@covers("connectors show")
@pytest.mark.parametrize(
    ("reply", "text", "accounts", "unreadable"),
    [
        ((404, b"{}"), "could not be read", None, True),
        ((200, b'{"ok":true,"result":{"accounts":[]}}'), "none", [], False),
        ((200, b'{"ok":true,"result":{}}'), "could not be read", None, True),
        ((200, b"not JSON"), "could not be read", None, True),
        ((400, b"{}"), "could not be read", None, True),
        ((500, b"{}"), "could not be read", None, True),
        ((502, b"{}"), "could not be read", None, True),
        ((503, b"{}"), "could not be read", None, True),
    ],
)
def test_connectors_show_tells_no_accounts_from_unreadable_ones(
    account_deps, capsys, reply, text, accounts, unreadable
) -> None:
    deps, fake = account_deps
    fake.routes[("GET", "/connectors/shed/accounts")] = lambda _: reply
    assert run(["connectors", "show", "shed"], deps) == 0
    out = capsys.readouterr().out
    assert out.startswith("id: shed\n")
    assert out.endswith(f"\naccounts: {text}\n")
    assert run(["connectors", "show", "shed", "--json"], deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert (body["id"], body["accounts"]) == ("shed", accounts)
    assert body["accounts_unreadable"] is unreadable


@covers("connectors show")
@pytest.mark.parametrize(
    ("status", "slug"),
    [
        (401, "not-logged-in"),
        (403, "not-logged-in"),
        (409, "busy"),
        (429, "rate-limited"),
    ],
)
def test_connectors_show_reports_a_refused_accounts_read(
    account_deps, capsys, status, slug
) -> None:
    deps, fake = account_deps
    fake.routes[("GET", "/connectors/shed/accounts")] = lambda _: (status, b"{}")
    assert run(["connectors", "show", "shed", "--json"], deps) != 0
    body = json.loads(capsys.readouterr().out)
    assert body["error"]["type"].endswith(f"#{slug}")


@pytest.mark.parametrize(
    "argv",
    [
        ["goals", "show", "../feed"],
        ["tasks", "runs", "--task", ""],
        ["tasks", "pause", "a/b", "--yes"],
        ["tasks", "resume", "..", "--yes"],
        ["--transport", "browser", "tasks", "pause", "frost", "--yes"],
        ["connectors", "show", "a/b"],
        ["--transport", "browser", "goals", "list"],
        ["--transport", "browser", "tasks", "list"],
        ["--transport", "browser", "connectors", "list"],
    ],
    ids=" ".join,
)
def test_account_reads_are_refused_with_nothing_sent(account_deps, argv) -> None:
    deps, fake = account_deps
    assert run(argv, deps) == 2
    assert fake.received == []


def test_debug_wire_never_prints_an_item_id(account_deps, capsys) -> None:
    deps, _ = account_deps
    assert run(["--debug-wire", "connectors", "show", "shed"], deps) == 0
    err = capsys.readouterr().err
    assert "<- 200 /connectors " in err
    assert "shed" not in err
    assert "north" not in err


@covers("voice tts")
def test_failed_capture_suggests_list_only(
    muse: FakeMuse,
    _pool: BrowserPool,
    store: SessionStore,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import shlex

    from musectl.cli import build_parser

    monkeypatch.setattr(E2EGateway, "capture_timeout_s", 0.3)
    monkeypatch.setattr(asyncio, "run", _pool.loop.run_until_complete)
    monkeypatch.setattr(navigation, "async_playwright", _pool.driver)
    monkeypatch.setenv("MUSECTL_TELEMETRY", "0")
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)

    out = tmp_path / "out"
    deps = _deps(muse, store, "deadcard", _pool)
    code = run(
        ["voice", "tts", "Hello.", "--voice", "Helio", "--out-dir", str(out)],
        deps,
    )
    assert code == 43
    captured = capsys.readouterr()
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 2

    problem = json.loads(lines[0])
    assert problem["type"].endswith("#capture-failed")
    assert problem["exit_code"] == 43
    assert "chat media" not in str(problem["detail"])

    hint = lines[1]
    command = hint.split("`")[1]
    assert command == "musectl --transport noise chat media --list --type audio"
    assert "manual" in hint.lower()
    assert "consent" in hint.lower()
    assert "cache" in hint.lower()
    assert "--env-file" in hint
    assert "--profile" in hint
    parsed = build_parser().parse_args(shlex.split(command)[1:])
    assert parsed.command == "chat"
    assert parsed.chat_command == "media"
    assert parsed.list is True
    assert parsed.type == ["audio"]
    assert muse.submissions == 1
    assert [path for path in out.rglob("*") if path.is_file()] == []
