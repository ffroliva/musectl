"""Shared local muse.ai stand-in server for adapter and end-to-end tests."""

from __future__ import annotations

import asyncio
import json
import struct
import sys
import threading
import time
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Browser, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError

from musectl.adapters.browser.gateway import PlaywrightGateway

PAGE = (Path(__file__).parent / "fake_muse.html").read_bytes()


def make_usage_body(percent: object = 1, status: str = "SUFFICIENT") -> bytes:
    """The usage server action's reply; the quota resets on 2026-06-01 00:00 UTC."""
    usage = {"percentUsed": percent, "resetsAt": 1780272000, "quotaStatus": status}
    record = {
        "success": True,
        "subscription": {"tier": {"name": "Muse Free"}, "usage": usage},
    }
    return f'0:{{"a":"$@1"}}\n1:{json.dumps(record)}\n'.encode()


USAGE_BODY = make_usage_body()
AUTH_COOKIE_NAME = "muse_session"
AUTH_COOKIE_VALUE = "e2e-token"
AUTH_COOKIE = f"{AUTH_COOKIE_NAME}={AUTH_COOKIE_VALUE}"
# As measured: signed out, a chat address such as /thread/<id> goes to "/".
SIGN_IN_PAGE = (
    b"<!doctype html><html><body><p>Sign in</p><script>"
    b"if (location.pathname !== '/') history.replaceState(null, '', '/' + location.search);"
    b"</script></body></html>"
)


def make_vp8l(width: int, height: int) -> bytes:
    """Build a minimal lossless WebP decodable by Chromium and ``domain.inspect``."""
    bits = 0
    nbits = 0
    out = bytearray()

    def put(value: int, count: int) -> None:
        nonlocal bits, nbits
        bits |= (value & ((1 << count) - 1)) << nbits
        nbits += count
        while nbits >= 8:
            out.append(bits & 0xFF)
            bits >>= 8
            nbits -= 8

    put(0x2F, 8)
    put(width - 1, 14)
    put(height - 1, 14)
    put(0, 1)  # alpha_is_used
    put(0, 3)  # version
    put(0, 1)  # no transforms
    put(0, 1)  # no color cache
    put(0, 1)  # no meta prefix codes
    for symbol in (0, 0, 0, 255, 0):
        put(1, 1)  # simple code
        put(0, 1)  # one symbol
        if symbol <= 1:
            put(0, 1)
            put(symbol, 1)
        else:
            put(1, 1)
            put(symbol, 8)
    if nbits:
        out.append(bits & 0xFF)
    body = bytes(out)
    if len(body) % 2:
        body += b"\x00"
    payload = b"WEBP" + b"VP8L" + struct.pack("<I", len(out)) + body
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def _mp4_box(kind: bytes, body: bytes) -> bytes:
    return (len(body) + 8).to_bytes(4, "big") + kind + body


def make_mp4(width: int = 1280, height: int = 720, duration_ms: int = 10_000) -> bytes:
    """Build a minimal MP4 with ``ftyp``, ``mdat``, ``mvhd`` and ``tkhd`` boxes."""
    mvhd_body = (
        bytes(12)
        + (1000).to_bytes(4, "big")
        + duration_ms.to_bytes(4, "big")
        + bytes(80)
    )
    size = (width << 16).to_bytes(4, "big") + (height << 16).to_bytes(4, "big")
    trak = _mp4_box(b"trak", _mp4_box(b"tkhd", bytes(76) + size))
    return (
        _mp4_box(b"ftyp", b"isom" + bytes(4))
        + _mp4_box(b"mdat", bytes(32))
        + _mp4_box(b"moov", _mp4_box(b"mvhd", mvhd_body) + trak)
    )


DEFAULT_MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x00\xff\xe3\x14\xc0" + bytes(44)
DEFAULT_WEBP = make_vp8l(1152, 648)
DEFAULT_MP4 = make_mp4(1280, 720, 10_000)


ACCOUNT_SETTINGS = {
    "theme": "Blue",
    "connectors_permission": "always_ask",
    "web_access_permission": "auto_allow",
    "live_avatar": True,
    "browser.upload_files": "Ask",
    "voice": "Calming Shawl",
}


class FakeMuse(ThreadingHTTPServer):
    request_queue_size = 128  # Windows refuses what does not fit; a browser opens many
    submissions = 0
    submit_delay_s = 0.0
    files = 0  # attachments sent with the last prompt
    image_bytes = DEFAULT_WEBP
    video_bytes = DEFAULT_MP4
    check_status = 200  # POST /api/auth/check
    usage_status = 200  # the usage server action
    usage_body = USAGE_BODY
    usage_reads = 0

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.prompts: list[str] = []
        self.settings: dict[str, object] = dict(ACCOUNT_SETTINGS)
        self.setting_changes: list[list[object]] = []
        self.pages: list[str] = []  # paths the chat page was loaded from
        self.authed_checks = 0
        self.login_checks: list[bool] = []

    def handle_error(self, request: Any, client_address: Any) -> None:
        # A browser that closes hangs up on its last requests; anything else is a fault.
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)

    def reset(self) -> None:
        self.submissions = 0
        self.submit_delay_s = 0.0
        self.files = 0
        self.prompts = []
        self.settings = dict(ACCOUNT_SETTINGS)
        self.setting_changes = []
        self.pages = []
        self.authed_checks = 0
        self.login_checks.clear()
        self.image_bytes = DEFAULT_WEBP
        self.video_bytes = DEFAULT_MP4
        self.check_status = 200
        self.usage_status = 200
        self.usage_body = USAGE_BODY
        self.usage_reads = 0

    def url(self, scenario: str) -> str:
        host, port = self.server_address[:2]
        return f"http://{host!s}:{port}/?s={scenario}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        assert isinstance(self.server, FakeMuse)
        parsed = urlsplit(self.path)
        if parsed.path == "/settings":
            self._send("application/json", json.dumps(self.server.settings).encode())
            return
        if parsed.path == "/media/image.webp":
            self._send("image/webp", self.server.image_bytes)
            return
        if parsed.path == "/media/video.mp4":
            self._send("video/mp4", self.server.video_bytes)
            return
        if parsed.path == "/_test/auth-later":
            ready = False in self.server.login_checks and self.server.check_status in (
                200,
                401,
                403,
            )
            self._send(
                "application/json",
                json.dumps({"ready": ready}).encode(),
                headers={"Cache-Control": "no-store"},
            )
            return
        query = parse_qs(parsed.query)
        scenario = query.get("s", [""])[0]
        # status=N answers the page load with N; empty=1 leaves its body out.
        status = int(query.get("status", ["200"])[0])
        page = b"" if "empty" in query else PAGE
        self.server.pages.append(parsed.path)
        if scenario in ("auth_denied", "auth_later"):
            self._send(
                "text/html; charset=utf-8",
                page,
                headers={"Set-Cookie": "consent=yes; Path=/"},
                status=status,
            )
            return
        if scenario in ("auth_login", "auth_api"):
            self._send(
                "text/html; charset=utf-8",
                PAGE,
                headers={"Set-Cookie": f"{AUTH_COOKIE}; Path=/; HttpOnly"},
            )
            return
        if scenario == "auth_session":
            cookies = self.headers.get("Cookie") or ""
            if AUTH_COOKIE not in cookies:
                self._send("text/html; charset=utf-8", SIGN_IN_PAGE)
                return
            self.server.authed_checks += 1
        self._send("text/html; charset=utf-8", page, status=status)

    def do_POST(self) -> None:
        assert isinstance(self.server, FakeMuse)
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length) if length > 0 else b""
        if self.path == "/api/auth/check":
            signed_in = AUTH_COOKIE in (self.headers.get("Cookie") or "")
            self.server.login_checks.append(signed_in)
            self._send(
                "application/json",
                b'{"ok":true}' if signed_in else b'{"ok":false}',
                status=self.server.check_status,
            )
        elif self.path == "/settings":
            name, value = json.loads(body)
            self.server.setting_changes.append([name, value])
            self.server.settings[name] = value
            self._send("application/json", b"{}")
        elif self.path.startswith("/submit?files="):
            time.sleep(self.server.submit_delay_s)
            self.server.submissions += 1
            self.server.files = int(self.path.rsplit("=", 1)[1])
            if body:
                self.server.prompts.append(body.decode("utf-8", errors="replace"))
            self._send("text/plain", b"")
        elif self.path == "/limited":
            self._send("text/plain", b"", status=429)
        else:
            if self.path == "/usage":
                self.server.usage_reads += 1
            status = self.server.usage_status
            body = self.server.usage_body if status == 200 else b""
            self._send("text/x-component", body, status=status)

    def _send(
        self,
        kind: str,
        body: bytes,
        headers: dict[str, str] | None = None,
        status: int = 200,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def start_fake_muse() -> Iterator[FakeMuse]:
    """Run ``FakeMuse`` on a loopback ephemeral port for the duration of a suite."""
    server = FakeMuse()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


class BrowserPool:
    """One Playwright driver and headless Chromium shared across a test module.

    Each test still gets its own isolated ``BrowserContext`` loaded from its
    own ``SessionStore`` on disk, avoiding repeated Chromium cold start/teardown.
    """

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.pw: Playwright | None = None
        self.browser: Browser | None = None

    def start(self) -> None:
        async def _boot() -> None:
            self.pw = await async_playwright().start()
            self.browser = await asyncio.wait_for(
                self.pw.chromium.launch(headless=True), timeout=15.0
            )

        self.loop.run_until_complete(asyncio.wait_for(_boot(), timeout=20.0))

    def stop(self) -> None:
        async def _shutdown() -> None:
            if self.browser is not None:
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(self.browser.close(), 5.0)
            if self.pw is not None:
                with suppress(PlaywrightError, TimeoutError):
                    await asyncio.wait_for(self.pw.stop(), 5.0)
            current = asyncio.current_task()
            pending = [t for t in asyncio.all_tasks() if t is not current]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

        try:
            self.loop.run_until_complete(_shutdown())
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
        finally:
            self.loop.close()

    def run(self, call: Any, timeout_s: float = 60.0) -> Any:
        return self.loop.run_until_complete(asyncio.wait_for(call, timeout_s))

    @asynccontextmanager
    async def driver(self) -> AsyncGenerator[Playwright]:
        assert self.pw is not None
        yield self.pw


class Fast(PlaywrightGateway):
    """Headless ``PlaywrightGateway`` with short timeouts for local tests."""

    # Roomy where the awaited thing appears, so a loaded machine does not flake.
    load_timeout_s = 15.0  # a new browser on a busy machine; the product allows 20
    accept_timeout_s = 5.0
    quiet_s = 0.3
    media_quiet_s = 3.0
    reply_quiet_s = 0.3
    poll_s = 0.05
    capture_timeout_s = 3.0
    view_timeout_s = 3.0
    upload_timeout_s = 5.0
    section_timeout_s = 3.0
    headless = True
    session_domains = ("127.0.0.1",)  # the local page's cookie host
