"""Static build-output tests pinning accessibility and performance costs of the docs site."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Browser, Route

ROOT = Path(__file__).resolve().parents[2]

AUDITED_PAGES = (
    "index.html",
    "configuration/index.html",
    "usage/index.html",
    "404.html",
)


class _A11yParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.search_dialogs: list[dict[str, str | None]] = []
        self.brand_links: list[tuple[dict[str, str | None], str]] = []
        self._stack: list[tuple[str, dict[str, str | None], list[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if tag == "div" and "md-search" in classes and attr_map.get("role") == "dialog":
            self.search_dialogs.append(attr_map)
        if tag == "a" and "nb-brand" in classes:
            self._stack.append(("brand", attr_map, []))

    def handle_data(self, data: str) -> None:
        for _kind, _attrs, parts in self._stack:
            parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if not self._stack:
            return
        kind, attr_map, parts = self._stack[-1]
        if kind == "brand" and tag == "a":
            self._stack.pop()
            text = " ".join("".join(parts).split())
            self.brand_links.append((attr_map, text))


def _parse_a11y(path: Path) -> _A11yParser:
    parser = _A11yParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser


def test_search_dialog_has_accessible_name(built_site: Path) -> None:
    """Pin Lighthouse aria-dialog-name: div.md-search[role=dialog] must have a name."""
    for rel in AUDITED_PAGES:
        parsed = _parse_a11y(built_site / rel)
        assert parsed.search_dialogs, f"{rel}: missing div.md-search dialog"
        for dialog in parsed.search_dialogs:
            name = (
                dialog.get("aria-label") or dialog.get("aria-labelledby") or ""
            ).strip()
            assert name, f"{rel}: div.md-search[role=dialog] missing accessible name"


def test_brand_links_match_visible_label_text(built_site: Path) -> None:
    """Pin Lighthouse label-content-name-mismatch on brand links."""
    for rel in AUDITED_PAGES:
        parsed = _parse_a11y(built_site / rel)
        assert parsed.brand_links, f"{rel}: missing .nb-brand link"
        for attrs, visible_text in parsed.brand_links:
            aria_label = attrs.get("aria-label")
            if aria_label is not None:
                assert visible_text.lower() in aria_label.lower(), (
                    f"{rel}: aria-label {aria_label!r} does not contain visible text {visible_text!r}"
                )


def test_head_swaps_no_js_class_before_first_paint(built_site: Path) -> None:
    """Pin desktop docs/404 CLS (0.203): flip no-js -> js in <head> before paint."""
    for rel in AUDITED_PAGES:
        html = (built_site / rel).read_text(encoding="utf-8")
        head = html.split("</head>", 1)[0]
        assert 'classList.remove("no-js")' in head, (
            f"{rel}: <head> must remove no-js before first paint"
        )
        assert 'classList.add("js")' in head, (
            f"{rel}: <head> must add js before first paint"
        )


class _AssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[dict[str, str | None]] = []
        self.stylesheets: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "script" and attr_map.get("src"):
            self.scripts.append(attr_map)
        elif tag == "link" and (attr_map.get("rel") or "").lower() == "stylesheet":
            self.stylesheets.append(attr_map)


def _parse_assets(path: Path) -> _AssetParser:
    parser = _AssetParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser


def test_external_scripts_are_deferred(built_site: Path) -> None:
    """Pin render-blocking scripts: every external <script src> must carry defer."""
    for rel in AUDITED_PAGES:
        parsed = _parse_assets(built_site / rel)
        assert parsed.scripts, f"{rel}: expected external scripts"
        blocking = [
            s["src"]
            for s in parsed.scripts
            if "defer" not in s and "async" not in s and s.get("type") != "module"
        ]
        assert not blocking, f"{rel}: render-blocking scripts without defer: {blocking}"


def test_non_home_pages_omit_home_assets(built_site: Path) -> None:
    """Pin unused home.css (67 KB) and home.js (68 KB) on docs and 404 pages."""
    for rel in ("configuration/index.html", "usage/index.html", "404.html"):
        parsed = _parse_assets(built_site / rel)
        css_hrefs = [link.get("href") or "" for link in parsed.stylesheets]
        js_srcs = [script.get("src") or "" for script in parsed.scripts]
        assert not any("stylesheets/home.css" in h for h in css_hrefs), (
            f"{rel}: must not load home.css"
        )
        assert not any("javascripts/home.js" in s for s in js_srcs), (
            f"{rel}: must not load home.js"
        )

    home = _parse_assets(built_site / "index.html")
    assert any(
        "stylesheets/home.css" in (l.get("href") or "") for l in home.stylesheets
    )
    assert any("javascripts/home.js" in (s.get("src") or "") for s in home.scripts)


def test_short_hyphenated_inline_code_marked_at_build_time(built_site: Path) -> None:
    """Pin build-time nb-code-nowrap so docs pages do not need home.js for inline flags."""
    usage_html = (built_site / "usage" / "index.html").read_text(encoding="utf-8")
    assert '<code class="nb-code-nowrap">--out-file</code>' in usage_html


def test_home_defers_material_stylesheets(built_site: Path) -> None:
    """Pin render-blocking Material CSS (26 KiB br, 82% unused) on the home page."""
    home_html = (built_site / "index.html").read_text(encoding="utf-8")
    # Strip <noscript> fallback before checking active render-blocking stylesheets.
    active_html = home_html.split("<noscript>")[0] + home_html.split("</noscript>")[-1]
    parser = _AssetParser()
    parser.feed(active_html)
    parser.close()

    material_links = [
        link
        for link in parser.stylesheets
        if "assets/stylesheets/main." in (link.get("href") or "")
        or "assets/stylesheets/palette." in (link.get("href") or "")
    ]
    assert len(material_links) == 2, "index.html should keep Material CSS for search"
    for link in material_links:
        assert link.get("media") == "print", (
            f"index.html: Material CSS should load non-blocking: {link}"
        )
        assert link.get("onload"), f"index.html: deferred CSS missing onload: {link}"
    assert "<noscript>" in home_html


class _ImgParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.images: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "img":
            self.images.append(dict(attrs))


def test_home_lcp_image_has_fetchpriority_and_responsive_srcset(
    built_site: Path,
) -> None:
    """Pin Lighthouse lcp-discovery-insight and image-delivery-insight (93-115 KiB) on home."""
    parser = _ImgParser()
    parser.feed((built_site / "index.html").read_text(encoding="utf-8"))
    parser.close()

    bridge = next(
        (img for img in parser.images if "bridge.webp" in (img.get("src") or "")),
        None,
    )
    assert bridge is not None, "index.html: missing bridge.webp LCP image"
    assert bridge.get("fetchpriority") == "high", (
        "bridge.webp must set fetchpriority='high'"
    )
    srcset = bridge.get("srcset") or ""
    assert "bridge-640.webp 640w" in srcset, (
        f"bridge.webp missing 640w responsive variant in srcset: {srcset!r}"
    )
    assert bridge.get("sizes"), "bridge.webp must declare sizes"
    small = built_site / "assets" / "examples" / "bridge-640.webp"
    assert small.is_file(), "assets/examples/bridge-640.webp missing from built site"
    assert small.stat().st_size < 45_000, (
        f"bridge-640.webp too large: {small.stat().st_size} bytes"
    )


def test_home_hidden_example_image_is_lazy(built_site: Path) -> None:
    """Pin offscreen slide image competing with LCP download on mobile."""
    parser = _ImgParser()
    parser.feed((built_site / "index.html").read_text(encoding="utf-8"))
    parser.close()

    lighthouse = next(
        (img for img in parser.images if "lighthouse.webp" in (img.get("src") or "")),
        None,
    )
    assert lighthouse is not None, "index.html: missing lighthouse.webp"
    assert lighthouse.get("loading") == "lazy", (
        f"hidden lighthouse.webp should be loading='lazy', got {lighthouse.get('loading')!r}"
    )


def test_home_js_batches_scroll_reveal_reads_before_writes() -> None:
    """Pin Lighthouse forced-reflow-insight (home.js scroll-reveal layout thrashing)."""
    js = (ROOT / "docs" / "javascripts" / "home.js").read_text(encoding="utf-8")
    scroll_block = js.split("// ---------- SCROLL REVEAL ----------", 1)[1].split(
        "// Initialize default panel state", 1
    )[0]
    assert (
        "for (const el of root.querySelectorAll(ENTRANCE_PIECES))" not in scroll_block
    ), (
        "home.js interleaves getBoundingClientRect() and classList.add('nb-wait') in one loop"
    )
    assert "getBoundingClientRect().top" in scroll_block
    assert 'classList.add("nb-wait")' in scroll_block


def test_home_js_avoids_forced_reflow_on_initial_overview_mount() -> None:
    """Pin forced synchronous layout from replayAllOverviewIcons() on initial mount."""
    js = (ROOT / "docs" / "javascripts" / "home.js").read_text(encoding="utf-8")
    assert "replayAllOverviewIcons(opts.animate !== false)" in js, (
        "initial activateCard('overview', { animate: false }) must not force offsetWidth reflow"
    )


def test_404_page_reserves_game_and_path_before_deferred_js(built_site: Path) -> None:
    """Pin 404 CLS (0.232 mobile / 0.281 desktop): reserve game and path before 404.js runs."""
    css_404 = (ROOT / "docs" / "stylesheets" / "404.css").read_text(encoding="utf-8")
    assert ".nb-404:not(.nb-404--ready) .nb-404-game" not in css_404, (
        "404.css hides .nb-404-game until 404.js executes, shifting the footer"
    )
    assert ".no-js" in css_404
    assert ".nb-404-game" in css_404

    html_404 = (built_site / "404.html").read_text(encoding="utf-8")
    assert "data-nb-404-path-row" in html_404
    body = html_404.split("<body", 1)[1]
    script = body.split("<script", 1)[1]
    msg = "404.html must populate the requested path before first paint"
    assert "textContent" in body, msg
    assert "data-nb-404-path-row" in script, msg


def test_every_referenced_stylesheet_and_script_is_built(built_site: Path) -> None:
    """main.html names Material's hashed assets, which a theme upgrade renames."""
    site_path = "/musectl/"
    for rel in AUDITED_PAGES:
        parsed = _parse_assets(built_site / rel)
        refs = [link.get("href") for link in parsed.stylesheets]
        refs += [script.get("src") for script in parsed.scripts]
        for ref in refs:
            url = urlsplit(ref or "")
            if url.scheme or url.netloc:
                continue
            if url.path.startswith("/"):
                target = built_site / url.path.removeprefix(site_path)
            else:
                target = (built_site / rel).parent / url.path
            assert target.is_file(), f"{rel}: {ref} is not in the built site"


_POSTERS = "[...document.querySelectorAll('.nb-home video')].map(v => v.poster.split('/').pop())"


def test_video_previews_wait_for_the_page(built_site: Path, browser: Browser) -> None:
    """Pin mobile LCP: a preview must not compete with the home page's main picture."""
    base = "https://ffroliva.github.io/musectl/"  # Material swaps pages only at this address

    def serve(route: Route) -> None:
        path = built_site / urlsplit(route.request.url).path.removeprefix("/musectl/")
        path = path / "index.html" if path.is_dir() else path
        route.fulfill(path=path) if path.is_file() else route.abort()

    page = browser.new_page()
    page.route(f"{base}**", serve)
    order: list[str] = []
    page.on("request", lambda r: order.append(r.url.rsplit("/", 1)[-1]))
    page.expose_function("loaded", lambda: order.append("LOAD"))
    page.add_init_script("addEventListener('load', () => loaded())")
    page.goto(base)
    page.wait_for_function(f"{_POSTERS}.length === 4 && {_POSTERS}.every(Boolean)")
    assert "beach-sunset.webp" not in order[: order.index("LOAD")]

    # A swap has no load event.
    page.evaluate("window.kept = true")
    page.locator("a[href$='usage/']").first.evaluate("a => a.click()")
    page.wait_for_function("!document.querySelector('.nb-home')")
    page.locator("a.nb-brand").first.evaluate("a => a.click()")
    page.wait_for_function(f"{_POSTERS}.length === 4 && {_POSTERS}.every(Boolean)")
    assert page.evaluate("window.kept") is True
    page.close()
