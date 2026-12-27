"""SEO and built-site checks for the musectl documentation site."""

from __future__ import annotations

import json
import posixpath
import re
import runpy
import struct
import tomllib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
WEBSITE = ROOT / "website"
MKDOCS_YML = WEBSITE / "mkdocs.yml"
SITE_URL = "https://ffroliva.github.io/musectl/"
SOCIAL_IMAGE_URL = f"{SITE_URL}assets/social.png"

EXPECTED_PAGE_PATHS = (
    "index.html",
    "authentication/index.html",
    "usage/index.html",
    "recipes/index.html",
    "problems/index.html",
    "architecture/index.html",
    "configuration/index.html",
    "development/index.html",
    "security/index.html",
    "privacy/index.html",
    "live-verification-v0.2.0/index.html",
    "okf/index.html",
    "okf/013-ci-shard-timing/index.html",
    "reference/voice-list/index.html",
)


@dataclass
class ParsedPage:
    ids: set[str] = field(default_factory=set)
    hrefs: list[str] = field(default_factory=list)
    title: str = ""
    meta_by_name: dict[str, str] = field(default_factory=dict)
    meta_by_property: dict[str, str] = field(default_factory=dict)
    links: list[tuple[str, str]] = field(default_factory=list)
    json_ld: list[str] = field(default_factory=list)
    h1_count: int = 0
    images: list[tuple[str, str]] = field(default_factory=list)


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.data = ParsedPage()
        self._in_title = False
        self._title_parts: list[str] = []
        self._in_json_ld = False
        self._json_ld_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        el_id = attr_map.get("id")
        if el_id:
            self.data.ids.add(el_id)
        if tag == "h1":
            self.data.h1_count += 1
        elif tag == "img":
            self.data.images.append(
                (attr_map.get("src") or "", (attr_map.get("alt") or "").strip())
            )
        if tag == "a":
            href = attr_map.get("href")
            if href is not None:
                self.data.hrefs.append(href)
        elif tag == "title":
            self._in_title = True
            self._title_parts = []
        elif tag == "meta":
            content = attr_map.get("content") or ""
            name = attr_map.get("name")
            prop = attr_map.get("property")
            if name:
                self.data.meta_by_name[name.lower()] = content
            if prop:
                self.data.meta_by_property[prop.lower()] = content
        elif tag == "link":
            rel = (attr_map.get("rel") or "").lower()
            href = attr_map.get("href") or ""
            if rel and href:
                self.data.links.append((rel, href))
        elif tag == "script" and (attr_map.get("type") or "").lower() == (
            "application/ld+json"
        ):
            self._in_json_ld = True
            self._json_ld_parts = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_title:
            self._in_title = False
            self.data.title = "".join(self._title_parts).strip()
        elif tag == "script" and self._in_json_ld:
            self._in_json_ld = False
            self.data.json_ld.append("".join(self._json_ld_parts).strip())

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        if self._in_json_ld:
            self._json_ld_parts.append(data)


def _parse_html(path: Path) -> ParsedPage:
    parser = _PageParser()
    parser.feed(path.read_text(encoding="utf-8"))
    parser.close()
    return parser.data


def _page_files(site_dir: Path) -> list[Path]:
    return sorted(
        p
        for p in site_dir.rglob("*.html")
        if p.relative_to(site_dir).as_posix() != "404.html"
    )


def _sitemap_locs(site_dir: Path) -> list[str]:
    sitemap = site_dir / "sitemap.xml"
    assert sitemap.is_file(), "sitemap.xml not generated"
    text = sitemap.read_text(encoding="utf-8")
    return [loc.strip() for loc in re.findall(r"<loc>([^<]+)</loc>", text)]


def _expected_canonical(rel_posix: str) -> str:
    if rel_posix == "index.html":
        return SITE_URL
    if rel_posix.endswith("/index.html"):
        return f"{SITE_URL}{rel_posix.removesuffix('index.html')}"
    return f"{SITE_URL}{rel_posix}"


def test_every_page_path_and_sitemap_entry_is_lowercase_without_underscores(
    built_site: Path,
) -> None:
    pages = [p.relative_to(built_site).as_posix() for p in _page_files(built_site)]
    assert pages

    bad_pages = [p for p in pages if p != p.lower() or "_" in p]
    assert not bad_pages, f"non-lowercase or underscore page paths: {bad_pages}"

    for expected in EXPECTED_PAGE_PATHS:
        assert expected in pages, f"missing expected lowercase page: {expected}"

    locs = _sitemap_locs(built_site)
    bad_locs = []
    for loc in locs:
        path = urlsplit(loc).path
        if path != path.lower() or "_" in path:
            bad_locs.append(loc)
    assert not bad_locs, f"non-lowercase or underscore sitemap entries: {bad_locs}"


def test_every_internal_link_and_anchor_resolves(built_site: Path) -> None:
    exact_files = {
        p.relative_to(built_site).as_posix()
        for p in built_site.rglob("*")
        if p.is_file()
    }
    parsed_cache: dict[str, ParsedPage] = {}

    def get_parsed(rel_posix: str) -> ParsedPage:
        if rel_posix not in parsed_cache:
            parsed_cache[rel_posix] = _parse_html(built_site / rel_posix)
        return parsed_cache[rel_posix]

    broken: list[str] = []
    for page_path in _page_files(built_site):
        src_rel = page_path.relative_to(built_site).as_posix()
        src_dir = posixpath.dirname(src_rel)
        page = get_parsed(src_rel)
        for href in page.hrefs:
            if not href or href.startswith(
                ("http://", "https://", "mailto:", "tel:", "javascript:", "data:")
            ):
                continue
            parts = urlsplit(href)
            raw_path = unquote(parts.path)
            fragment = unquote(parts.fragment)

            if not raw_path:
                target_rel = src_rel
            else:
                if raw_path.startswith("/musectl/"):
                    candidate = raw_path.removeprefix("/musectl/")
                elif raw_path.startswith("/"):
                    candidate = raw_path.lstrip("/")
                else:
                    candidate = posixpath.normpath(posixpath.join(src_dir, raw_path))
                if candidate in {"", "."}:
                    target_rel = "index.html"
                elif candidate in exact_files:
                    target_rel = candidate
                elif f"{candidate.rstrip('/')}/index.html" in exact_files:
                    target_rel = f"{candidate.rstrip('/')}/index.html"
                else:
                    broken.append(f"{src_rel}: broken href {href!r} -> {candidate!r}")
                    continue

            if fragment and target_rel.endswith(".html"):
                target_page = get_parsed(target_rel)
                if fragment not in target_page.ids:
                    broken.append(
                        f"{src_rel}: broken anchor {href!r} (#{fragment} not in {target_rel})"
                    )

    assert not broken, "\n".join(broken)


def test_canonical_links_and_sitemap_match_site_url(built_site: Path) -> None:
    assert f"site_url: {SITE_URL}" in MKDOCS_YML.read_text(encoding="utf-8")

    expected_urls: set[str] = set()
    for page_path in _page_files(built_site):
        rel = page_path.relative_to(built_site).as_posix()
        expected = _expected_canonical(rel)
        expected_urls.add(expected)
        parsed = _parse_html(page_path)
        canonicals = [
            href for rel_name, href in parsed.links if rel_name == "canonical"
        ]
        assert canonicals == [expected], (
            f"{rel}: expected canonical {expected!r}, got {canonicals!r}"
        )

    locs = _sitemap_locs(built_site)
    assert len(locs) == len(set(locs)), "duplicate entries in sitemap.xml"
    assert set(locs) == expected_urls


def test_unique_titles_and_search_descriptions_on_every_page(built_site: Path) -> None:
    titles: dict[str, str] = {}
    descriptions: dict[str, str] = {}

    for page_path in _page_files(built_site):
        rel = page_path.relative_to(built_site).as_posix()
        parsed = _parse_html(page_path)
        assert parsed.title, f"{rel}: missing <title>"
        desc = parsed.meta_by_name.get("description", "").strip()
        assert desc, f"{rel}: missing meta description"
        assert len(desc) < 160, (
            f"{rel}: description too long ({len(desc)} chars): {desc!r}"
        )
        assert len(parsed.title) <= 60, (
            f"{rel}: title too long ({len(parsed.title)} chars): {parsed.title!r}"
        )
        titles[rel] = parsed.title
        descriptions[rel] = desc

    assert len(titles) == len(set(titles.values())), f"duplicate titles: {titles}"
    assert len(descriptions) == len(set(descriptions.values())), (
        f"duplicate descriptions: {descriptions}"
    )

    assert "mcp server" in descriptions["index.html"].lower()
    assert "mcp server" in descriptions["mcp/index.html"].lower()

    combined = " ".join([*titles.values(), *descriptions.values()]).lower()
    for phrase in (
        "muse command line",
        "muse text to speech",
        "image and video from the terminal",
        "ai agent",
    ):
        assert phrase in combined, (
            f"missing search phrase {phrase!r} across titles/descriptions"
        )


def test_one_h1_alt_text_and_no_noindex_on_every_page(built_site: Path) -> None:
    for page_path in _page_files(built_site):
        rel = page_path.relative_to(built_site).as_posix()
        parsed = _parse_html(page_path)
        assert parsed.h1_count == 1, f"{rel}: {parsed.h1_count} h1 elements"
        no_alt = [src for src, alt in parsed.images if not alt]
        assert not no_alt, f"{rel}: images without alt text: {no_alt}"
        assert "noindex" not in parsed.meta_by_name.get("robots", "").lower(), rel


def test_sitemap_lists_every_navigation_page(built_site: Path) -> None:
    nav = MKDOCS_YML.read_text(encoding="utf-8").split("\nnav:\n")[1]
    pages = re.findall(r":\s+(\S+\.md)$", nav.split("\nplugins:")[0], re.MULTILINE)
    assert "INDEX.md" in pages
    assert "MCP.md" in pages
    normalize = runpy.run_path(str(WEBSITE / "hooks.py"))["_normalize_dest_uri"]
    locs = _sitemap_locs(built_site)
    for src in pages:
        dest = normalize(src, src.removesuffix(".md") + "/index.html")
        assert _expected_canonical(dest) in locs, src
    assert f"{SITE_URL}404.html" not in locs


def test_social_card_dimensions_and_size(built_site: Path) -> None:
    src_card = DOCS / "assets" / "social.png"
    built_card = built_site / "assets" / "social.png"
    assert src_card.is_file(), "docs/assets/social.png missing"
    assert built_card.is_file(), "assets/social.png missing from built site"

    data = src_card.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "social.png is not a valid PNG"
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (1200, 630)
    assert len(data) < 200_000, f"social.png too large: {len(data)} bytes"


def test_open_graph_and_twitter_tags_on_every_page(built_site: Path) -> None:
    for page_path in _page_files(built_site):
        rel = page_path.relative_to(built_site).as_posix()
        parsed = _parse_html(page_path)
        expected_url = _expected_canonical(rel)
        desc = parsed.meta_by_name.get("description", "")

        assert parsed.meta_by_property.get("og:type") == "website", rel
        assert parsed.meta_by_property.get("og:site_name") == "musectl", rel
        assert parsed.meta_by_property.get("og:title") == parsed.title, rel
        assert parsed.meta_by_property.get("og:description") == desc, rel
        assert parsed.meta_by_property.get("og:url") == expected_url, rel
        assert parsed.meta_by_property.get("og:image") == SOCIAL_IMAGE_URL, rel
        assert parsed.meta_by_property.get("og:image:width") == "1200", rel
        assert parsed.meta_by_property.get("og:image:height") == "630", rel
        og_alt = parsed.meta_by_property.get("og:image:alt", "")
        assert "musectl" in og_alt.lower(), rel

        assert parsed.meta_by_name.get("twitter:card") == "summary_large_image", rel
        assert parsed.meta_by_name.get("twitter:title") == parsed.title, rel
        assert parsed.meta_by_name.get("twitter:description") == desc, rel
        assert parsed.meta_by_name.get("twitter:image") == SOCIAL_IMAGE_URL, rel
        assert parsed.meta_by_name.get("twitter:image:alt") == og_alt, rel


class _FaqSectionParser(HTMLParser):
    """Extract (question, answer) pairs from the visible #faq section."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str]] = []
        self._in_faq = False
        self._faq_depth = 0
        self._in_q = False
        self._in_a = False
        self._q_parts: list[str] = []
        self._a_parts: list[str] = []
        self._current_q: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if not self._in_faq and tag == "section" and attr_map.get("id") == "faq":
            self._in_faq = True
            self._faq_depth = 1
            return
        if not self._in_faq:
            return
        if tag == "section":
            self._faq_depth += 1
        elif tag == "h3":
            self._in_q = True
            self._q_parts = []
        elif tag == "p" and self._current_q is not None:
            self._in_a = True
            self._a_parts = []

    def handle_endtag(self, tag: str) -> None:
        if not self._in_faq:
            return
        if tag == "section":
            self._faq_depth -= 1
            if self._faq_depth == 0:
                self._in_faq = False
        elif tag == "h3" and self._in_q:
            self._in_q = False
            self._current_q = " ".join("".join(self._q_parts).split())
        elif tag == "p" and self._in_a and self._current_q is not None:
            self._in_a = False
            answer = " ".join("".join(self._a_parts).split())
            self.items.append((self._current_q, answer))
            self._current_q = None

    def handle_data(self, data: str) -> None:
        if self._in_q:
            self._q_parts.append(data)
        elif self._in_a:
            self._a_parts.append(data)


def test_home_page_json_ld_software_application_and_faq_page(built_site: Path) -> None:
    home_html = (built_site / "index.html").read_text(encoding="utf-8")
    parsed = _parse_html(built_site / "index.html")
    assert len(parsed.json_ld) == 1, "home page must embed one JSON-LD block"

    raw_ld = parsed.json_ld[0]
    ld_lower = raw_ld.lower()
    assert '"offers"' not in ld_lower
    assert '"price"' not in ld_lower
    assert '"aggregaterating"' not in ld_lower

    doc = json.loads(raw_ld)
    assert doc["@context"] == "https://schema.org"
    graph = {node["@type"]: node for node in doc["@graph"]}
    assert set(graph) == {"SoftwareApplication", "FAQPage"}

    app = graph["SoftwareApplication"]
    assert app["name"] == "musectl"
    assert app["alternateName"] == "mctl"
    assert app["applicationCategory"] == "DeveloperApplication"
    assert app["operatingSystem"] == "Windows"
    assert app["url"] == SITE_URL
    assert app["downloadUrl"] == "https://pypi.org/project/musectl/"
    assert app["installUrl"] == "https://pypi.org/project/musectl/"
    assert "https://github.com/ffroliva/musectl" in app["sameAs"]
    assert "https://pypi.org/project/musectl/" in app["sameAs"]
    assert "not affiliated with meta" in app["description"].lower()
    assert isinstance(app["featureList"], list)
    assert len(app["featureList"]) >= 3
    assert "mcp server" in app["description"].lower()
    assert any("musectl mcp run" in feature for feature in app["featureList"])

    faq_ld = graph["FAQPage"]
    entities = faq_ld["mainEntity"]
    assert 4 <= len(entities) <= 7
    ld_pairs = []
    for item in entities:
        assert item["@type"] == "Question"
        ans = item["acceptedAnswer"]
        assert ans["@type"] == "Answer"
        ld_pairs.append((" ".join(item["name"].split()), " ".join(ans["text"].split())))

    mcp_answer = dict(ld_pairs)["Is there an MCP server for assistants?"]
    for fact in (
        "musectl mcp run",
        "speech, image and video generation",
        "read-only tools",
        "--no-spend",
    ):
        assert fact in mcp_answer

    # Visible FAQ sits directly below Quick start and matches JSON-LD text.
    qs_pos = home_html.index('id="quick-start"')
    faq_pos = home_html.index('id="faq"')
    refusals_pos = home_html.index('id="refusals"')
    assert qs_pos < faq_pos < refusals_pos

    faq_parser = _FaqSectionParser()
    faq_parser.feed(home_html)
    faq_parser.close()
    assert faq_parser.items == ld_pairs

    # Non-home pages do not repeat the home-page JSON-LD.
    for page_path in _page_files(built_site):
        if page_path.relative_to(built_site).as_posix() == "index.html":
            continue
        assert not _parse_html(page_path).json_ld, page_path


def test_llms_txt_served_at_site_root_with_key_facts(built_site: Path) -> None:
    src_llms = DOCS / "llms.txt"
    built_llms = built_site / "llms.txt"
    assert src_llms.is_file(), "docs/llms.txt missing"
    assert built_llms.is_file(), "llms.txt missing from built site root"

    text = built_llms.read_text(encoding="utf-8")
    assert text == src_llms.read_text(encoding="utf-8")
    assert text.startswith("# musectl\n")
    assert "## Key facts" in text
    assert text.index("## Key facts") < text.index("## Docs")

    lower = text.lower()
    assert "not affiliated with meta" in lower
    assert "https://pypi.org/project/musectl/" in text
    assert "playwright==1.65.3" in text
    assert f"{SITE_URL}llms.txt" in text
    assert "`musectl mcp run`" in text
    assert f"{SITE_URL}mcp/" in text

    # Every site URL in docs/llms.txt resolves to a built file and uses lowercase paths.
    site_links = re.findall(rf"{re.escape(SITE_URL)}([^\s)\]]*)", text)
    assert site_links, "llms.txt should link to site documentation pages"
    for rel in site_links:
        assert rel == rel.lower(), f"non-normalized URL: {rel}"
        assert "_" not in rel, f"non-normalized URL: {rel}"
        if not rel:
            assert (built_site / "index.html").is_file()
        elif rel.endswith("/"):
            assert (built_site / rel / "index.html").is_file(), rel
        else:
            assert (built_site / rel).is_file(), rel


def test_search_index_entries_resolve_to_rendered_pages_and_anchors(
    built_site: Path,
) -> None:
    index_path = built_site / "search" / "search_index.json"
    assert index_path.is_file(), "search/search_index.json missing"
    data = json.loads(index_path.read_text(encoding="utf-8"))
    docs = data.get("docs", [])
    assert docs

    locations = [entry["location"] for entry in docs]
    assert "#documentation-governance" not in locations
    assert "#topic-shortcuts" not in locations

    parsed_cache: dict[str, ParsedPage] = {}
    broken: list[str] = []
    for entry in docs:
        loc = entry["location"]
        path_part, _, fragment = loc.partition("#")
        if not path_part:
            rel_html = "index.html"
        elif path_part.endswith(".html"):
            rel_html = path_part
        else:
            rel_html = f"{path_part.rstrip('/')}/index.html"
        target = built_site / rel_html
        if not target.is_file():
            broken.append(f"missing page for search location {loc!r} -> {rel_html}")
            continue
        if fragment:
            if rel_html not in parsed_cache:
                parsed_cache[rel_html] = _parse_html(target)
            if fragment not in parsed_cache[rel_html].ids:
                broken.append(
                    f"broken search anchor {loc!r} (#{fragment} not in {rel_html})"
                )
    assert not broken, "\n".join(broken)


def test_json_ld_author_uses_github_handle_not_personal_name(
    built_site: Path,
) -> None:
    parsed = _parse_html(built_site / "index.html")
    assert len(parsed.json_ld) == 1
    doc = json.loads(parsed.json_ld[0])
    graph = {node["@type"]: node for node in doc["@graph"]}
    author = graph["SoftwareApplication"]["author"]
    assert author["name"] == "ffroliva"
    assert author["url"] == "https://github.com/ffroliva"


GOOGLE_VERIFICATION = "N-39d2HUgQFtHIR74IujGpie5UeqZ3izSIob2wUslyY"


def test_google_site_verification_is_on_the_home_page_only(built_site: Path) -> None:
    home = _parse_html(built_site / "index.html")
    assert home.meta_by_name.get("google-site-verification") == GOOGLE_VERIFICATION
    usage = _parse_html(built_site / "usage" / "index.html")
    assert "google-site-verification" not in usage.meta_by_name


def test_page_metadata_names_existing_pages_and_covers_testing() -> None:
    hooks = runpy.run_path(str(ROOT / "website" / "hooks.py"))
    missing = [uri for uri in hooks["PAGE_METADATA"] if not (DOCS / uri).is_file()]
    assert not missing, f"PAGE_METADATA entries without a page: {missing}"
    assert "TESTING.md" in hooks["PAGE_METADATA"]


def test_llms_txt_lists_the_history_commands() -> None:
    text = (DOCS / "llms.txt").read_text(encoding="utf-8")
    assert "`history list|clear`" in text
    assert "`musectl history clear --yes`" in text


@pytest.mark.parametrize("name", ["llms.txt", "docs/llms.txt", "README.md"])
def test_mcp_server_is_advertised(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    assert "MCP server" in text
    assert "musectl mcp run" in text
    assert "speech, image and video generation" in text
    assert "read-only tools" in text
    assert "--no-spend" in text


def test_package_metadata_is_searchable_and_links_back() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    assert "MCP server" in project["description"]
    assert len(project["description"]) <= 160
    assert {"meta-muse", "mcp-server", "text-to-speech"} <= set(project["keywords"])
    classifiers = project["classifiers"]
    assert "Operating System :: Microsoft :: Windows" in classifiers
    # An SPDX `license` expression and a license classifier are mutually exclusive.
    assert not [c for c in classifiers if c.startswith("License ::")]
    repository = "https://github.com/ffroliva/musectl"
    assert project["urls"] == {
        "Documentation": SITE_URL,
        "Repository": repository,
        "Changelog": f"{repository}/blob/main/CHANGELOG.md",
        "Issues": f"{repository}/issues",
    }


def test_pages_workflow_deploys_on_develop() -> None:
    workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(
        encoding="utf-8"
    )
    assert "branches: [develop]" in workflow
