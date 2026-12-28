"""Tests for the interactive documentation site 404 page."""

from __future__ import annotations

import functools
import http.server
import mimetypes
import re
import socketserver
import threading
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from playwright.sync_api import Browser, Response, expect

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
WEBSITE = ROOT / "website"

HTML_404 = WEBSITE / "overrides" / "404.html"
CSS_404 = DOCS / "stylesheets" / "404.css"
JS_404 = DOCS / "javascripts" / "404.js"
EXTRA_CSS = DOCS / "stylesheets" / "extra.css"

BASE_PREFIX = "/musectl"


class _GitHubPagesHandler(http.server.BaseHTTPRequestHandler):
    """Serve built_site case-sensitively under /musectl/, falling back to 404.html."""

    def __init__(
        self,
        *args: object,
        site_dir: Path,
        file_index: dict[str, Path],
        **kwargs: object,
    ) -> None:
        self.site_dir = site_dir
        self.file_index = file_index
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        raw_path = unquote(urlsplit(self.path).path)
        target: Path | None = None

        if raw_path == BASE_PREFIX or raw_path.startswith(f"{BASE_PREFIX}/"):
            rel = raw_path[len(BASE_PREFIX) :].lstrip("/")
            if rel in {"", "."}:
                target = self.file_index.get("index.html")
            elif rel in self.file_index:
                target = self.file_index[rel]
            else:
                target = self.file_index.get(f"{rel.rstrip('/')}/index.html")

        if target is not None:
            self._send_file(target, status=200)
            return

        not_found = self.site_dir / "404.html"
        self._send_file(not_found, status=404)

    def _send_file(self, path: Path, *, status: int) -> None:
        body = path.read_bytes()
        ctype, _ = mimetypes.guess_type(str(path))
        if path.suffix == ".woff2":
            ctype = "font/woff2"
        elif path.suffix == ".svg":
            ctype = "image/svg+xml"
        self.send_response(status)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    request_queue_size = 128  # Windows refuses what does not fit; a browser opens many
    allow_reuse_address = True


@pytest.fixture(scope="module")
def site_origin(built_site: Path) -> Iterator[str]:
    file_index = {
        p.relative_to(built_site).as_posix(): p
        for p in built_site.rglob("*")
        if p.is_file()
    }
    handler = functools.partial(
        _GitHubPagesHandler, site_dir=built_site, file_index=file_index
    )
    server = _ReusableTCPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_404_files_exist_and_stay_lean_safe_and_self_contained() -> None:
    html = HTML_404.read_text(encoding="utf-8")
    css = CSS_404.read_text(encoding="utf-8")
    js = JS_404.read_text(encoding="utf-8")

    # Asset URLs go through MkDocs url filter / base_url
    assert (
        "'stylesheets/404.css' | url" in html or '"stylesheets/404.css" | url' in html
    )
    assert "'javascripts/404.js' | url" in html or '"javascripts/404.js" | url' in html
    assert not re.search(r"https?://", html)

    # No unsafe DOM HTML sinks, no sound, no external requests, kept compact
    for forbidden in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "AudioContext",
        "new Audio",
        "http://",
        "https://",
    ):
        assert forbidden not in js, f"forbidden token in 404.js: {forbidden}"
    assert len(js.splitlines()) <= 300, f"404.js too long: {len(js.splitlines())} lines"

    # CSS: no gradients, no external URLs, no @import, no duplicated --nb-* tokens
    assert not re.search(r"(linear|radial|conic)-gradient\s*\(", css, re.IGNORECASE)
    assert not re.search(r"url\s*\(\s*['\"]?https?://", css, re.IGNORECASE)
    assert "@import" not in css
    assert "prefers-reduced-motion" in css
    assert "touch-action: none" in css

    extra_tokens = set(
        re.findall(r"(--nb-[a-z0-9-]+)\s*:", EXTRA_CSS.read_text(encoding="utf-8"))
    )
    css_tokens = set(re.findall(r"(--nb-[a-z0-9-]+)\s*:", css))
    assert not (extra_tokens & css_tokens), (
        f"duplicated --nb-* tokens in 404.css: {sorted(extra_tokens & css_tokens)}"
    )


def test_suggests_recipes_for_typo_and_uppercase_paths(
    browser: Browser, site_origin: str
) -> None:
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    try:
        for req_path in ("/musectl/recipies/", "/musectl/RECIPES/"):
            resp = page.goto(f"{site_origin}{req_path}", wait_until="networkidle")
            assert resp is not None
            assert resp.status == 404
            assert page.locator("[data-nb-404-path]").text_content() == req_path
            guess = page.locator("[data-nb-404-guess]")
            assert guess.is_visible(), f"expected suggestion for {req_path}"
            assert "Recipes" in (guess.text_content() or "")
            assert guess.get_attribute("href") == "/musectl/recipes/"

        # Old uppercase + underscore path normalizes to lowercase hyphenated page
        resp = page.goto(
            f"{site_origin}/musectl/LIVE_VERIFICATION_v0.2.0/",
            wait_until="networkidle",
        )
        assert resp is not None
        assert resp.status == 404
        guess = page.locator("[data-nb-404-guess]")
        assert guess.is_visible()
        assert "Live verification v0.2.0" in (guess.text_content() or "")
        assert guess.get_attribute("href") == "/musectl/live-verification-v0.2.0/"

        # Unrelated path shows no guess
        resp = page.goto(
            f"{site_origin}/musectl/totally-unknown-xyzzy-999/",
            wait_until="networkidle",
        )
        assert resp is not None
        assert resp.status == 404
        assert not page.locator("[data-nb-404-guess-wrap]").is_visible()
    finally:
        context.close()


def test_xss_path_renders_as_plain_text_and_runs_nothing(
    browser: Browser, site_origin: str
) -> None:
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    payload = "<img src=x onerror=window.__xss=1>"
    try:
        resp = page.goto(
            f"{site_origin}/musectl/{payload}",
            wait_until="networkidle",
        )
        assert resp is not None
        assert resp.status == 404
        assert page.evaluate("() => window.__xss === undefined")
        assert page.locator("[data-nb-404-path] img").count() == 0
        shown = page.locator("[data-nb-404-path]").text_content() or ""
        assert payload in shown
    finally:
        context.close()


def test_deep_path_loads_all_assets_without_errors_or_external_requests(
    browser: Browser, site_origin: str
) -> None:
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    responses: list[Response] = []
    page_errors: list[Exception] = []
    page.on("response", lambda r: responses.append(r))
    page.on("pageerror", lambda e: page_errors.append(e))

    deep_url = f"{site_origin}/musectl/deep/nested/missing/page/"
    try:
        resp = page.goto(deep_url, wait_until="networkidle")
        assert resp is not None
        assert resp.status == 404
        assert not page_errors

        asset_responses = [r for r in responses if r.url != deep_url]
        assert asset_responses
        for r in asset_responses:
            assert r.url.startswith(site_origin), f"external request: {r.url}"
            assert r.status == 200, f"asset failed ({r.status}): {r.url}"

        urls = [r.url for r in asset_responses]
        assert any(u.endswith("/musectl/stylesheets/404.css") for u in urls)
        assert any(u.endswith("/musectl/javascripts/404.js") for u in urls)
        assert any(u.endswith("/musectl/stylesheets/extra.css") for u in urls)
    finally:
        context.close()


def test_break_the_404_keyboard_serve_brick_hit_and_focus_scoping(
    browser: Browser, site_origin: str
) -> None:
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    try:
        page.goto(f"{site_origin}/musectl/missing/", wait_until="networkidle")
        page.wait_for_function("() => window.__musectl404")

        # Idle until visitor asks; 3 balls; bricks present
        initial = page.evaluate("() => window.__musectl404.state()")
        assert initial["status"] == "idle"
        assert initial["balls"] == 3
        assert initial["bricksLeft"] > 20

        # Pressing Space while canvas does not have focus must NOT start the game
        page.locator("h1").click()
        page.keyboard.press("Space")
        after_unfocused = page.evaluate("() => window.__musectl404.state()")
        assert after_unfocused["status"] == "idle"

        # Touch-action: none on canvas only
        touch_actions = page.evaluate(
            """() => ({
                canvas: getComputedStyle(document.querySelector('[data-nb-404-canvas]')).touchAction,
                body: getComputedStyle(document.body).touchAction,
            })"""
        )
        assert touch_actions["canvas"] == "none"
        assert touch_actions["body"] != "none"

        # Focusing canvas and pressing Space serves the ball
        canvas = page.locator("[data-nb-404-canvas]")
        canvas.focus()
        page.keyboard.press("Space")
        started = page.evaluate("() => window.__musectl404.state()")
        assert started["status"] == "playing"

        # Stepping deterministically drives the ball into a brick and removes it
        after_steps = page.evaluate(
            """() => {
                const api = window.__musectl404;
                const startBricks = api.state().bricksLeft;
                for (let i = 0; i < 240; i++) {
                    api.step(1 / 60);
                    if (api.state().bricksLeft < startBricks) break;
                }
                return api.state();
            }"""
        )
        assert after_steps["bricksLeft"] < initial["bricksLeft"]
        readout = page.locator("[data-nb-404-bricks]").text_content() or ""
        assert str(after_steps["bricksLeft"]) in readout
    finally:
        context.close()


def test_mobile_390px_reduced_motion_and_no_js_fallback(
    browser: Browser, site_origin: str
) -> None:
    # 390px mobile + reduced motion
    mobile = browser.new_context(
        viewport={"width": 390, "height": 844},
        reduced_motion="reduce",
    )
    page = mobile.new_page()
    try:
        page.goto(f"{site_origin}/musectl/recipies/", wait_until="networkidle")
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth - window.innerWidth"
        )
        assert overflow <= 0, f"horizontal overflow at 390px: {overflow}px"

        # Game still plays with prefers-reduced-motion, with zero particles/shake
        page.locator("[data-nb-404-canvas]").focus()
        page.keyboard.press("Space")
        st = page.evaluate(
            """() => {
                const api = window.__musectl404;
                const startBricks = api.state().bricksLeft;
                for (let i = 0; i < 240; i++) {
                    api.step(1 / 60);
                    if (api.state().bricksLeft < startBricks) break;
                }
                return api.state();
            }"""
        )
        assert st["status"] == "playing"
        assert st["particles"] == 0
        assert st["shake"] == 0
    finally:
        mobile.close()

    # JavaScript disabled fallback
    no_js = browser.new_context(
        viewport={"width": 1280, "height": 800},
        java_script_enabled=False,
    )
    page = no_js.new_page()
    try:
        resp = page.goto(f"{site_origin}/musectl/missing/", wait_until="load")
        assert resp is not None
        assert resp.status == 404
        assert "404" in (page.locator("h1").text_content() or "")
        home = page.locator("[data-nb-404-home]")
        assert home.is_visible()
        assert home.get_attribute("href") == "/musectl/"
        assert not page.locator("[data-nb-404-game]").is_visible()
    finally:
        no_js.close()


def test_404_layout_centered_wide_desktop_attached_tag_and_playable_390px(
    browser: Browser, site_origin: str
) -> None:
    # Wide desktop: card is wider, centered in content area, and no detached floating tag
    desktop = browser.new_context(
        viewport={"width": 1440, "height": 900}, reduced_motion="reduce"
    )
    page = desktop.new_page()
    try:
        page.goto(f"{site_origin}/musectl/missing/", wait_until="networkidle")
        layout = page.evaluate(
            """() => {
                const content = document.querySelector('.md-content').getBoundingClientRect();
                const card = document.querySelector('.nb-404-card').getBoundingClientRect();
                const tag = document.querySelector('.nb-404-tab-tag');
                const tagRect = tag ? tag.getBoundingClientRect() : null;
                return {
                    contentLeft: content.left,
                    contentRight: content.right,
                    cardLeft: card.left,
                    cardRight: card.right,
                    cardWidth: card.width,
                    tagFloatingAbove: Boolean(tagRect && tagRect.bottom < card.top - 1),
                };
            }"""
        )
        assert layout["cardWidth"] >= 880, f"desktop card too narrow: {layout}"
        left_gap = layout["cardLeft"] - layout["contentLeft"]
        right_gap = layout["contentRight"] - layout["cardRight"]
        assert abs(left_gap - right_gap) <= 30, (
            f"desktop card not centered in content area: left_gap={left_gap:.1f}, right_gap={right_gap:.1f}"
        )
        assert not layout["tagFloatingAbove"], (
            "Break the 404 tag floats detached above card"
        )
    finally:
        desktop.close()

    # 390px mobile: taller canvas with larger rendered bricks/ball/paddle and no overflow
    mobile = browser.new_context(
        viewport={"width": 390, "height": 844}, reduced_motion="reduce"
    )
    page = mobile.new_page()
    try:
        page.goto(f"{site_origin}/musectl/missing/", wait_until="networkidle")
        page.wait_for_function("() => window.__musectl404")
        info = page.evaluate(
            """() => {
                const canvas = document.querySelector('[data-nb-404-canvas]').getBoundingClientRect();
                return {
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                    canvasWidth: canvas.width,
                    canvasHeight: canvas.height,
                    state: window.__musectl404.state(),
                };
            }"""
        )
        assert info["overflow"] <= 0, (
            f"horizontal overflow at 390px: {info['overflow']}px"
        )
        assert info["canvasHeight"] >= 280, (
            f"390px canvas too short: {info['canvasWidth']:.1f}x{info['canvasHeight']:.1f}"
        )
        assert info["state"].get("ballCssRadius", 0) >= 7.5, (
            f"390px ball too small: {info['state']}"
        )
        assert info["state"].get("paddleCssHeight", 0) >= 12, (
            f"390px paddle too small: {info['state']}"
        )
        assert info["state"].get("brickCssHeight", 0) >= 18, (
            f"390px bricks too small: {info['state']}"
        )
    finally:
        mobile.close()


@pytest.mark.parametrize("key", ["Enter", "Space", None])
def test_404_search_button_opens_search(
    browser: Browser, site_origin: str, key: str | None
) -> None:
    page = browser.new_page()
    try:
        page.goto(f"{site_origin}/musectl/missing/", wait_until="networkidle")
        search = page.locator("button[data-nb-404-search]")
        if key is None:
            search.click()
        else:
            search.press(key)
        expect(page.locator(".md-search__input")).to_be_focused()
        assert page.locator("#__search").is_checked()
    finally:
        page.close()
