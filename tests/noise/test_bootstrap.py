"""Tests for the standard-library HTTPS Hatch bootstrap."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from uuid import UUID

import pytest

from musectl.adapters.noise.bootstrap import (
    HatchBootstrap,
    UrllibBootstrap,
    authenticated,
    bootstrap,
    parse_bootstrap_page,
)
from musectl.adapters.noise.secret import Secret
from musectl.domain.problem import NotSent

VALID_GATEWAY = "wss://vm-01.metaaivm.com/hatch"
VALID_VM = "vm-alpha-01"
VALID_AUTH = "page-auth-token-canary"
VALID_ADMISSION = "admission-token-canary"
VALID_NOTARY = "notary-token-canary"
VALID_VIEWER_ID = "100042998877"

VALID_HTML = (
    '<script>self.__next_f.push([1,"'
    f'\\"gatewayUrl\\":\\"{VALID_GATEWAY.replace("/", r"\\/")}\\",'
    f'\\"vmName\\":\\"{VALID_VM}\\",'
    f'\\"authToken\\":\\"{VALID_AUTH}\\",'
    '\\"viewerLocale\\":\\"en-US\\"'
    '"])</script>'
)


class FakeHttp:
    """In-memory ``BootstrapHttp`` recording every call and returning canned responses."""

    def __init__(
        self,
        *,
        page: tuple[int, str] = (200, VALID_HTML),
        posts: Mapping[str, tuple[int, object | None]] | None = None,
    ) -> None:
        self._page = page
        self._posts: dict[str, tuple[int, object | None]] = {
            "/api/auth/check": (200, {"ok": True, "viewer_id": VALID_VIEWER_ID}),
            "/api/hatch/vm/wake": (200, {"status": "ready"}),
            "/api/hatch/token": (
                200,
                {"token": VALID_ADMISSION, "notary_token": VALID_NOTARY},
            ),
        }
        if posts is not None:
            self._posts.update(posts)
        self.post_calls: list[tuple[str, dict[str, object]]] = []
        self.page_calls = 0

    async def get_page(self) -> tuple[int, str]:
        self.page_calls += 1
        return self._page

    async def post_json(
        self, path: str, body: Mapping[str, object]
    ) -> tuple[int, object | None]:
        self.post_calls.append((path, dict(body)))
        return self._posts[path]


def _slug(exc: NotSent) -> str:
    return exc.problem.type.rsplit("#", 1)[-1]


def test_parse_finds_escaped_fields() -> None:
    html = (
        '<script>self.__next_f.push([1,"'
        r"\"gatewayUrl\":\"wss:\/\/vm-9.metaaivm.com\/ws\","
        r"\"vmName\":\"vm-esc\","
        r"\"authToken\":\"tok\\\"esc\","
        r"\"viewerLocale\":\"pt-BR\","
        r"\"notaryToken\":\"notary-esc\""
        '"])</script>'
    )

    fields = parse_bootstrap_page(html)

    assert fields == {
        "gatewayUrl": "wss://vm-9.metaaivm.com/ws",
        "vmName": "vm-esc",
        "authToken": 'tok"esc',
        "viewerLocale": "pt-BR",
        "notaryToken": "notary-esc",
    }

    double_escaped = (
        r"\"gatewayUrl\":\"wss:\\/\\/vm-9.metaaivm.com\\/ws\","
        r"\"gatewayUrl\":\"wss:\\/\\/second.metaaivm.com\\/ws\","
        r"\"vmName\":\"raw\qname\","
        r"\"notaryToken\":null"
    )
    assert parse_bootstrap_page(double_escaped) == {
        "gatewayUrl": "wss://vm-9.metaaivm.com/ws",
        "vmName": r"raw\qname",
    }


def test_parse_plain_fields() -> None:
    html = (
        '<script type="application/json">'
        '{"gatewayUrl": "wss://vm-2.metaaivm.com/ws", '
        '"vmName": "vm-plain", '
        '"authToken": "tok-plain", '
        '"viewerLocale": "en-GB", '
        '"notaryToken": null}'
        "</script>"
    )

    fields = parse_bootstrap_page(html)

    assert fields == {
        "gatewayUrl": "wss://vm-2.metaaivm.com/ws",
        "vmName": "vm-plain",
        "authToken": "tok-plain",
        "viewerLocale": "en-GB",
    }
    assert "notaryToken" not in fields


@pytest.mark.parametrize("missing", ["gatewayUrl", "vmName", "authToken"])
def test_missing_fields_with_auth_ok_is_protocol_changed(missing: str) -> None:
    payload = {
        "gatewayUrl": VALID_GATEWAY,
        "vmName": VALID_VM,
        "authToken": VALID_AUTH,
    }
    del payload[missing]
    http = FakeHttp(
        page=(200, f"<script>{json.dumps(payload)}</script>"),
        posts={"/api/auth/check": (200, {"ok": True, "viewer_id": VALID_VIEWER_ID})},
    )

    bootstrap_arg = bootstrap(http)
    with pytest.raises(NotSent) as exc:
        asyncio.run(bootstrap_arg)

    assert _slug(exc.value) == "protocol-changed"
    assert [path for path, _ in http.post_calls] == ["/api/auth/check"]


@pytest.mark.parametrize(
    "check_response",
    [
        (200, {"ok": False}),
        (401, {"error": "unauthorized"}),
        (403, None),
    ],
)
def test_missing_fields_with_auth_not_ok_is_not_logged_in(
    check_response: tuple[int, object | None],
) -> None:
    http = FakeHttp(
        page=(200, "<html><body>sign in</body></html>"),
        posts={"/api/auth/check": check_response},
    )

    bootstrap_arg = bootstrap(http)
    with pytest.raises(NotSent) as exc:
        asyncio.run(bootstrap_arg)

    assert _slug(exc.value) == "not-logged-in"
    assert [path for path, _ in http.post_calls] == ["/api/auth/check"]


def test_wake_then_token_order_and_bodies() -> None:
    http = FakeHttp()

    result = asyncio.run(bootstrap(http))

    assert isinstance(result, HatchBootstrap)
    assert [path for path, _ in http.post_calls] == [
        "/api/auth/check",
        "/api/hatch/vm/wake",
        "/api/hatch/token",
    ]

    check_body = http.post_calls[0][1]
    assert check_body == {}

    wake_body = http.post_calls[1][1]
    assert set(wake_body.keys()) == {
        "vm_id",
        "retry_count",
        "connect_attempt_id",
        "open_id",
        "away_ms",
        "wake_trigger",
    }
    assert wake_body["vm_id"] == VALID_VM
    assert wake_body["retry_count"] == 0
    assert wake_body["away_ms"] == 0
    assert wake_body["wake_trigger"] == "mount"
    attempt_id = UUID(str(wake_body["connect_attempt_id"]))
    open_id = UUID(str(wake_body["open_id"]))
    assert attempt_id.version == 4
    assert open_id.version == 4
    assert attempt_id != open_id

    token_body = http.post_calls[2][1]
    assert set(token_body.keys()) == {"vmAddress", "vmName"}
    assert token_body["vmAddress"] == VALID_GATEWAY
    assert token_body["vmName"] == VALID_VM


def test_socket_params_keys() -> None:
    http_with_notary = FakeHttp()
    with_notary = asyncio.run(bootstrap(http_with_notary))
    params_with = with_notary.socket_params()
    assert set(params_with.keys()) == {
        "vm_id",
        "auth_token",
        "notary_token",
    }
    assert isinstance(params_with["vm_id"], Secret)
    assert params_with["vm_id"].reveal() == VALID_VM
    assert isinstance(params_with["auth_token"], Secret)
    assert params_with["auth_token"].reveal() == VALID_ADMISSION
    assert isinstance(params_with["notary_token"], Secret)
    assert params_with["notary_token"].reveal() == VALID_NOTARY

    http_without_notary = FakeHttp(
        posts={"/api/hatch/token": (200, {"token": VALID_ADMISSION})}
    )
    without_notary = asyncio.run(bootstrap(http_without_notary))
    params_without = without_notary.socket_params()
    assert set(params_without.keys()) == {
        "vm_id",
        "auth_token",
    }
    assert "notary_token" not in params_without


def test_notary_falls_back_to_page_field_when_token_response_omits_it() -> None:
    page_with_notary = json.dumps(
        {
            "gatewayUrl": VALID_GATEWAY,
            "vmName": VALID_VM,
            "authToken": VALID_AUTH,
            "notaryToken": "page-notary-only",
        }
    )
    http = FakeHttp(
        page=(200, page_with_notary),
        posts={"/api/hatch/token": (200, {"token": VALID_ADMISSION})},
    )

    result = asyncio.run(bootstrap(http))

    assert result.notary is not None
    assert result.notary.reveal() == "page-notary-only"
    assert result.locale == "en-US"


def test_bootstrap_repr_hides_tokens() -> None:
    canaries = [
        "CANARY_VM_NAME",
        "wss://canary-vm.metaaivm.com/secret-path?x=CANARY_QUERY",
        "CANARY_PAGE_AUTH",
        "CANARY_ADMISSION_TOKEN",
        "CANARY_NOTARY_TOKEN",
        "CANARY_COOKIE_VALUE",
        "999888777666",
    ]
    page_json = json.dumps(
        {
            "gatewayUrl": canaries[1],
            "vmName": canaries[0],
            "authToken": canaries[2],
            "viewerLocale": "en-US",
        }
    )
    http_fake = FakeHttp(
        page=(200, page_json),
        posts={
            "/api/auth/check": (200, {"ok": True, "viewer_id": canaries[6]}),
            "/api/hatch/token": (
                200,
                {"token": canaries[3], "notary_token": canaries[4]},
            ),
        },
    )
    result = asyncio.run(bootstrap(http_fake))
    adapter = UrllibBootstrap(f"session={canaries[5]}")

    assert repr(result) == "HatchBootstrap(****)"
    assert str(result) == "HatchBootstrap(****)"
    assert f"{result}" == "HatchBootstrap(****)"

    rendered = "\n".join(
        [
            repr(result),
            str(result),
            repr(adapter),
            str(adapter),
            *(repr(v) for v in result.socket_params().values()),
            *(str(v) for v in result.socket_params().values()),
        ]
    )
    for canary in canaries:
        assert canary not in rendered


def test_account_key_is_hashed() -> None:
    raw_id = "77665544332211"
    http = FakeHttp(posts={"/api/auth/check": (200, {"ok": True, "viewer_id": raw_id})})

    result = asyncio.run(bootstrap(http))

    expected = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()
    assert result.account_key == expected
    assert raw_id not in result.account_key


@pytest.mark.parametrize(
    "bad_gateway",
    [
        "ws://vm-01.metaaivm.com/hatch",
        "https://vm-01.metaaivm.com/hatch",
        "wss://metaaivm.com/hatch",
        "wss://evilmetaaivm.com/hatch",
        "wss://vm-01.metaaivm.com.evil.com/hatch",
        "wss://.metaaivm.com/hatch",
        "wss://a..metaaivm.com/hatch",
        "wss://user:pass@vm-01.metaaivm.com/hatch",
        "wss://vm-01.metaaivm.com/hatch\r\n",
        "not-a-url",
    ],
)
def test_gateway_must_be_wss_metaaivm(bad_gateway: str) -> None:
    page = json.dumps(
        {
            "gatewayUrl": bad_gateway,
            "vmName": VALID_VM,
            "authToken": VALID_AUTH,
        }
    )
    http = FakeHttp(page=(200, page))

    bootstrap_arg = bootstrap(http)
    with pytest.raises(NotSent) as exc:
        asyncio.run(bootstrap_arg)

    assert _slug(exc.value) == "protocol-changed"
    assert bad_gateway not in exc.value.problem.detail
    assert [path for path, _ in http.post_calls] == ["/api/auth/check"]


@pytest.mark.parametrize(
    ("page", "posts", "expected_slug", "expected_status"),
    [
        ((401, "unauthorized"), {}, "not-logged-in", "401"),
        ((403, "forbidden"), {}, "not-logged-in", "403"),
        ((500, "boom"), {}, "network", "500"),
        ((503, "down"), {}, "network", "503"),
        ((429, "slow down"), {}, "rate-limited", "429"),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (429, None)},
            "rate-limited",
            "429",
        ),
        ((404, "missing"), {}, "protocol-changed", "404"),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (401, None)},
            "not-logged-in",
            "401",
        ),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (403, None)},
            "not-logged-in",
            "403",
        ),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (502, None)},
            "network",
            "502",
        ),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (400, None)},
            "protocol-changed",
            "400",
        ),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (200, None)},
            "protocol-changed",
            None,
        ),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (200, {"ok": False})},
            "not-logged-in",
            None,
        ),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (200, {"ok": "yes", "viewer_id": VALID_VIEWER_ID})},
            "protocol-changed",
            None,
        ),
        (
            (200, VALID_HTML),
            {"/api/auth/check": (200, {"ok": True})},
            "protocol-changed",
            None,
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/vm/wake": (401, None)},
            "not-logged-in",
            "401",
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/vm/wake": (503, None)},
            "network",
            "503",
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/vm/wake": (404, None)},
            "protocol-changed",
            "404",
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/vm/wake": (200, None)},
            "protocol-changed",
            None,
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/token": (403, None)},
            "not-logged-in",
            "403",
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/token": (500, None)},
            "network",
            "500",
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/token": (400, None)},
            "protocol-changed",
            "400",
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/token": (200, None)},
            "protocol-changed",
            None,
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/token": (200, {"notary_token": "x"})},
            "protocol-changed",
            None,
        ),
        (
            (200, VALID_HTML),
            {"/api/hatch/token": (200, {"token": "", "notary_token": "x"})},
            "protocol-changed",
            None,
        ),
        (
            (200, VALID_HTML),
            {
                "/api/hatch/token": (
                    200,
                    {"token": VALID_ADMISSION, "notary_token": 123},
                )
            },
            "protocol-changed",
            None,
        ),
    ],
)
def test_every_failure_is_not_sent(
    page: tuple[int, str],
    posts: dict[str, tuple[int, object | None]],
    expected_slug: str,
    expected_status: str | None,
) -> None:
    http = FakeHttp(page=page, posts=posts)

    bootstrap_arg = bootstrap(http)
    with pytest.raises(NotSent) as exc:
        asyncio.run(bootstrap_arg)

    assert _slug(exc.value) == expected_slug
    if expected_status is not None:
        assert expected_status in exc.value.problem.detail
    for secret in (VALID_AUTH, VALID_ADMISSION, VALID_NOTARY, VALID_VIEWER_ID):
        assert secret not in exc.value.problem.detail


def _start_server(
    handler_cls: type[BaseHTTPRequestHandler],
) -> tuple[ThreadingHTTPServer, str, threading.Thread]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    host, port = server.server_address[:2]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://{host}:{port}", thread


def test_urllib_adapter_against_local_server() -> None:
    recorded: list[dict[str, Any]] = []
    mode = {"scenario": "ok"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _capture(self, body: bytes = b"") -> None:
            recorded.append(
                {
                    "method": self.command,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                }
            )

        def _send(
            self,
            status: int,
            payload: bytes,
            content_type: str = "application/json",
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            self._capture()
            if mode["scenario"] == "same_origin_redirect" and self.path == "/":
                self._send(302, b"", "text/plain", {"Location": "/app"})
                return
            if mode["scenario"] == "page_401":
                self._send(401, b"denied", "text/plain")
                return
            self._send(200, VALID_HTML.encode("utf-8"), "text/html; charset=utf-8")

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            self._capture(raw)
            if self.path == "/api/auth/check":
                if mode["scenario"] == "rejected":
                    self._send(401, b'{"ok":true}')
                    return
                if mode["scenario"] == "non_json":
                    self._send(200, b"<html>not json</html>", "text/html")
                    return
                if mode["scenario"] == "post_503":
                    self._send(503, b'{"error":"overloaded"}')
                    return
                body = json.dumps({"ok": True, "viewer_id": VALID_VIEWER_ID}).encode()
                self._send(200, body)
                return
            if self.path == "/api/hatch/vm/wake":
                self._send(200, b'{"status":"awake"}')
                return
            if self.path == "/api/hatch/token":
                body = json.dumps(
                    {"token": VALID_ADMISSION, "notary_token": VALID_NOTARY}
                ).encode()
                self._send(200, body)
                return
            self._send(404, b"{}")

    server, base_url, thread = _start_server(Handler)
    try:
        adapter = UrllibBootstrap(
            "sid=canary-cookie; pref=1", locale="pt-BR", origin=base_url
        )
        result = asyncio.run(bootstrap(adapter))

        assert result.vm_name.reveal() == VALID_VM
        assert result.gateway_url.reveal() == VALID_GATEWAY
        assert result.admission.reveal() == VALID_ADMISSION
        assert result.notary is not None
        assert result.notary.reveal() == VALID_NOTARY
        assert result.locale == "en-US"
        assert (
            result.account_key
            == hashlib.sha256(VALID_VIEWER_ID.encode("utf-8")).hexdigest()
        )

        assert [r["path"] for r in recorded] == [
            "/",
            "/api/auth/check",
            "/api/hatch/vm/wake",
            "/api/hatch/token",
        ]
        for entry in recorded:
            headers = entry["headers"]
            assert headers["cookie"] == "sid=canary-cookie; pref=1"
            assert headers["accept-language"] == "pt-BR"
            assert "Chrome/" in headers["user-agent"]

        for entry in recorded[1:]:
            headers = entry["headers"]
            assert headers["content-type"] == "application/json"
            assert headers["origin"] == base_url
            assert headers["referer"] == f"{base_url}/"
            assert headers["sec-fetch-site"] == "same-origin"
            assert headers["sec-fetch-mode"] == "cors"
            assert headers["sec-fetch-dest"] == "empty"
            raw_text = entry["body"].decode("utf-8")
            assert ": " not in raw_text
            assert ", " not in raw_text

        recorded.clear()
        assert asyncio.run(authenticated("sid=canary", base_url, 5))
        assert [r["path"] for r in recorded] == ["/api/auth/check"]
        mode["scenario"] = "rejected"
        assert not asyncio.run(authenticated("sid=canary", base_url, 5))

        # Same-origin redirect is followed.
        mode["scenario"] = "same_origin_redirect"
        assert asyncio.run(adapter.get_page()) == (200, VALID_HTML)

        # Non-JSON POST response returns None -> protocol-changed NotSent.
        mode["scenario"] = "non_json"
        status, parsed = asyncio.run(adapter.post_json("/api/auth/check", {}))
        assert status == 200
        assert parsed is None
        check = authenticated("sid=canary", base_url, 5)
        with pytest.raises(NotSent) as malformed:
            asyncio.run(check)
        assert _slug(malformed.value) == "protocol-changed"

        # HTTP error statuses flow back as (status, ...) and map to NotSent.
        mode["scenario"] = "page_401"
        bootstrap_arg = bootstrap(adapter)
        with pytest.raises(NotSent) as exc_401:
            asyncio.run(bootstrap_arg)
        assert _slug(exc_401.value) == "not-logged-in"
        assert "401" in exc_401.value.problem.detail

        mode["scenario"] = "post_503"
        bootstrap_arg = bootstrap(adapter)
        with pytest.raises(NotSent) as exc_503:
            asyncio.run(bootstrap_arg)
        assert _slug(exc_503.value) == "network"
        assert "503" in exc_503.value.problem.detail

        # Default origin is fixed to https://muse.ai.
        default_adapter = UrllibBootstrap("sid=1")
        assert default_adapter._origin == "https://muse.ai"  # pyright: ignore[reportPrivateUsage]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize(
    "target_location",
    [
        "https://evil.example/steal?token=secret",
        "http://localhost:9/other-host",
        "https://127.0.0.1:443/scheme-change",
    ],
)
def test_redirect_off_host_is_refused(target_location: str) -> None:
    class RedirectHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            self.send_response(302)
            self.send_header("Location", target_location)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server, base_url, thread = _start_server(RedirectHandler)
    try:
        adapter = UrllibBootstrap("sid=canary", origin=base_url)
        get_page_arg = adapter.get_page()
        with pytest.raises(NotSent) as exc:
            asyncio.run(get_page_arg)

        assert _slug(exc.value) == "network"
        assert "evil.example" not in exc.value.problem.detail
        assert "token=secret" not in exc.value.problem.detail
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_urllib_empty_cookies_and_transport_errors_are_not_sent() -> None:
    empty = UrllibBootstrap("   ")
    bootstrap_arg = bootstrap(empty)
    with pytest.raises(NotSent) as exc_empty:
        asyncio.run(bootstrap_arg)
    assert _slug(exc_empty.value) == "not-logged-in"

    class FailingOpener:
        def __init__(self, error: BaseException) -> None:
            self._error = error

        def open(
            self,
            fullurl: urllib.request.Request,
            data: bytes | None = None,
            timeout: float = 0,
        ) -> Any:
            raise self._error

    for error in (
        TimeoutError("secret-timeout-detail"),
        urllib.error.URLError(TimeoutError("secret-wrapped-timeout")),
        urllib.error.URLError("secret-dns-failure"),
        OSError("secret-connection-reset"),
    ):
        adapter = UrllibBootstrap("sid=1", opener=FailingOpener(error))
        get_page_arg = adapter.get_page()
        with pytest.raises(NotSent) as exc:
            asyncio.run(get_page_arg)
        assert _slug(exc.value) == "network"
        assert "secret-" not in exc.value.problem.detail

    with pytest.raises(ValueError):
        UrllibBootstrap("sid=1", origin="file:///etc/passwd")

    post_json_arg = UrllibBootstrap("sid=1").post_json("//evil.example/x", {})
    with pytest.raises(ValueError):
        asyncio.run(post_json_arg)
