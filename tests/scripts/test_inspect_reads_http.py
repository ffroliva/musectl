"""The parts of ``tools/inspect/inspect_reads_http.py`` that need no network."""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from musectl import configurator
from musectl.domain.usage import Usage

_TOOL = Path(__file__).parents[2] / "tools" / "inspect" / "inspect_reads_http.py"
if not _TOOL.is_file():  # the sdist ships the tests without tools/inspect
    pytest.skip("tools/inspect is not here", allow_module_level=True)
_SPEC = importlib.util.spec_from_file_location("inspect_reads_http", _TOOL)
assert _SPEC
assert _SPEC.loader
probe = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = probe
_SPEC.loader.exec_module(probe)

_USAGE = Usage("Free", 1, datetime(2026, 6, 1, tzinfo=UTC), "SUFFICIENT", None, 5, 5)
_PAYLOAD = (
    b'1:{"success":true,"subscription":{"tier":{"name":"Free"},'
    b'"usage":{"percentUsed":2,"resetsAt":1780272000,"quotaStatus":"SUFFICIENT"},'
    b'"topupBalance":5,"topupTotal":5}}'
)


def test_the_name_beside_an_action_id_is_found() -> None:
    chunk = 'x=(0,r.createServerReference)("abc123",r.callServer,void 0,r.f,"getPlan")'
    assert probe.action_name(chunk, "abc123") == "getPlan"
    assert probe.action_name(chunk, "zzz999") is None
    assert probe.action_name('a("abc123",b),c("other")', "abc123") is None


def test_only_scripts_of_the_page_origin_are_fetched() -> None:
    html = (
        '<script src="/a.js"></script><script async src="https://cdn.example/b.js">'
        '</script><script src="https://muse.ai/c.js?dpl=dpl_9"></script>'
    )
    assert probe.script_urls(html, "https://muse.ai/") == [
        "https://muse.ai/a.js",
        "https://muse.ai/c.js?dpl=dpl_9",
    ]
    assert probe.deployment_id(html) == "dpl_9"
    assert probe.deployment_id("<html>") is None


def test_replays_stop_at_the_first_status_other_than_200() -> None:
    statuses = iter([200, 429, 200])
    pauses: list[float] = []
    results = probe.replay(
        [("one", {}, "c"), ("two", {}, "c"), ("three", {}, "")],
        lambda headers, cookies: (next(statuses), _PAYLOAD, 0.1),
        _USAGE,
        pauses.append,
    )
    assert [r["variant"] for r in results] == ["one", "two"]
    assert results[0]["differs"] == ["percent_used"]
    assert pauses == [probe.PAUSE_S, probe.PAUSE_S]


def test_an_unreadable_reply_is_named_and_not_copied() -> None:
    (result,) = probe.replay(
        [("one", {}, "")],
        lambda headers, cookies: (401, b"sign in, secret-token", 0.1),
        _USAGE,
        lambda seconds: None,
    )
    assert result == {
        "variant": "one",
        "status": 401,
        "seconds": 0.1,
        "usage": "MuseProblem",
    }


def test_a_secret_is_found_also_when_json_escapes_it() -> None:
    secrets = {"cookie s": 'quoted"value-1', "action id": "0123456789", "label": ""}
    report = json.dumps({"a": 'quoted"value-1'})
    assert probe.leaks(report, secrets) == ["cookie s"]
    assert probe.leaks('{"a": 1}', secrets) == []


class _Redirects(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()


@pytest.fixture
def redirecting() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Redirects)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def test_a_redirected_replay_is_reported_and_not_followed(redirecting: str) -> None:
    assert probe.request(redirecting, {}, b"[]")[0] == 303


def test_no_answer_is_status_zero_and_not_a_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise ConnectionResetError

    monkeypatch.setattr("urllib.request.OpenerDirector.open", refuse)
    assert probe.request("https://muse.ai/", {})[:2] == (0, b"")


_PAGE = b'<html data-dpl-id="dpl_new"><script src="/a.js"></script></html>'
_SEEN = {
    "headers": {"next-action": "0123456789abcdef", "x-deployment-id": "dpl_old"},
    "body": "[]",
    "url": "https://muse.ai/settings",
    "usage": _USAGE,
    "seconds": 1.0,
    "requests": [],
    "scripts": {},
}
_COOKIES = "muse_session=a-long-session-value-123"


def _fake_site(
    monkeypatch: pytest.MonkeyPatch, script_status: int
) -> list[tuple[str, dict[str, str], bytes | None]]:
    calls: list[tuple[str, dict[str, str], bytes | None]] = []

    def request(url: str, headers: dict[str, str], data: bytes | None = None):
        calls.append((url, headers, data))
        if data is not None:
            return 200, _PAYLOAD, 0.1
        if url.endswith(".js"):
            return script_status, b"x", 0.1
        return 200, _PAGE, 0.1

    monkeypatch.setattr(probe, "request", request)
    monkeypatch.setattr(probe, "PAUSE_S", 0)
    return calls


def test_scripts_get_no_cookie_and_replays_go_where_settings_posted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _fake_site(monkeypatch, 200)

    report, secrets = probe.inspect(_SEEN, _COOKIES)

    assert [headers for url, headers, _ in calls if url.endswith(".js")] == [{}]
    assert {url for url, _, data in calls if data is not None} == {_SEEN["url"]}
    assert report["no_browser"]["action_in_a_listed_script"] is False
    assert [r["variant"] for r in report["replays"]] == [
        "as_sent",
        "without_router_state",
        "deployment_from_page",
        "without_cookies",
    ]
    assert probe.leaks(json.dumps(report), secrets) == []


def test_a_rate_limited_script_stops_the_replays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _fake_site(monkeypatch, 429)

    report, _ = probe.inspect(_SEEN, _COOKIES)

    assert report["replays"] == []
    assert all(data is None for _, _, data in calls)
    assert report["no_browser"]["script_status_other_than_200"] == 429
    assert report["no_browser"]["action_in_a_listed_script"] is None


def test_the_probe_opens_the_session_of_the_profile_in_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # a single profile that is not `default`, so a fixed folder name cannot pass
    session = configurator.home() / "profile_work" / "session.json"
    session.parent.mkdir(parents=True)
    session.write_text('{"cookies": []}', encoding="utf-8")
    opened: list[Path] = []

    async def browse(state_path: Path) -> None:
        opened.append(state_path)
        raise TimeoutError

    monkeypatch.setattr(probe, "browse", browse)
    monkeypatch.setattr(sys, "argv", ["probe", "--out", str(tmp_path / "r.json")])
    assert probe.main() == 1
    assert opened == [session]


def test_no_hand_run_tool_reads_the_session_from_the_home_root() -> None:
    root = _TOOL.parents[2]
    tools = [*root.glob("tools/inspect/*.py"), *root.glob("tests/spike/*.py")]
    assert [p.name for p in tools if "default_home" in p.read_text("utf-8")] == []
