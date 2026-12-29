"""MkDocs hooks for musectl documentation site URLs and SEO metadata."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

DOCS = Path(__file__).resolve().parent.parent / "docs"

# Per-page (html_title, meta_description) keyed by source Markdown URI.
# Every description stays under 160 characters and avoids editing docs/*.md.
PAGE_METADATA: dict[str, tuple[str, str]] = {
    "INDEX.md": (
        "musectl: Meta Muse command line for speech, images and video",
        (
            "Meta Muse command line and MCP server: Muse text to speech, image and video "
            "from the terminal or an AI agent on your own account. Not affiliated with Meta."
        ),
    ),
    "USAGE.md": (
        "Muse commands: speech, image and video reference - musectl",
        (
            "Full musectl and mctl command reference for Muse text to speech (voice tts), "
            "image t2i/i2i, video t2v/i2v/r2v, credits, --json output and exit codes."
        ),
    ),
    "RECIPES.md": (
        "Recipes: Muse speech, image and video workflows - musectl",
        (
            "Step-by-step Meta Muse command line recipes: narrate scripts, two-speaker "
            "dialogue, animate stills, keep a subject across clips, and run from an AI agent."
        ),
    ),
    "VOICES.md": (
        "Voices: Muse text to speech examples and dialogue - musectl",
        (
            "Voice aliases, catalog styles, copy-and-run musectl speech examples, "
            "dialogue pairings and text choices for shaping delivery."
        ),
    ),
    "AUTHENTICATION.md": (
        "Authentication: sign in to Meta Muse, no API key - musectl",
        (
            "One-time musectl auth login saves your muse.ai browser session in ~/.musectl "
            "or MUSECTL_HOME for headless runs, status checks, logout and multiple accounts."
        ),
    ),
    "CONFIGURATION.md": (
        "Configuration: install, Chromium and output paths - musectl",
        (
            "Install musectl and mctl on Python 3.12+, download Playwright Chromium, set "
            "MUSECTL_HOME, and control MP3, WebP and MP4 output directories and file names."
        ),
    ),
    "problems.md": (
        "Error envelope: RFC 9457 problems and exit codes - musectl",
        (
            "Every musectl failure returns an RFC 9457 problem object with retryable, "
            "remediation and stable exit codes for shell scripts and AI agent error handling."
        ),
    ),
    "ARCHITECTURE.md": (
        "Architecture: ports, adapters and Chromium driver - musectl",
        (
            "How musectl structures domain validation, application use cases and "
            "Playwright adapters to drive muse.ai chat safely without automatic retries."
        ),
    ),
    "ENGINE_RULES.md": (
        "Engine rules: guarding Muse quota and accounts - musectl",
        (
            "The ten operating rules of musectl, with the tests that prove each one "
            "and the parts that are not yet enforced."
        ),
    ),
    "DEVELOPMENT.md": (
        "Development: local setup, tests and checks - musectl",
        (
            "Set up a musectl checkout with uv, run pytest, ruff, pyright, pip-audit "
            "and zizmor against local fixtures without touching muse.ai or spending quota."
        ),
    ),
    "TESTING.md": (
        "Testing: unit, integration and live tiers - musectl",
        (
            "The musectl test tiers: unit tests, integration tests against a local copy "
            "of the muse.ai page, and opt-in live verification before final releases."
        ),
    ),
    "SECURITY.md": (
        "Security: threat model, cookies and quota guards - musectl",
        (
            "Security model for musectl: local ~/.musectl session cookies, no password "
            "storage, optional telemetry, pre-flight input checks and prompt-injection guards."
        ),
    ),
    "MCP.md": (
        "Meta Muse MCP server: image, video and speech - musectl",
        (
            "Unofficial Meta Muse MCP server (musectl mcp run): image, video and speech "
            "tools on your own account, with spending off until you opt in, plus "
            "read-only tools."
        ),
    ),
    "PRIVACY.md": (
        "Privacy: local files, history and site privacy - musectl",
        (
            "What musectl stores in ~/.musectl and history.db, file permissions, "
            "what is sent to muse.ai, MUSECTL_HISTORY and auth logout, plus docs site privacy."
        ),
    ),
    "LIVE_VERIFICATION.md": (
        "Live verification: all release runs - musectl",
        (
            "Summary of every live muse.ai verification run across musectl releases: "
            "dates, platforms, plans, passed tests, initial failures and unverified areas."
        ),
    ),
    "LIVE_VERIFICATION_v0.2.0.md": (
        "Live verification v0.2.0: timings and limits - musectl",
        (
            "Measured muse.ai timings, MP3/WebP/MP4 outputs, Free-plan quota points "
            "and unverified items from v0.2.0 live runs on Windows 11."
        ),
    ),
    "LIVE_VERIFICATION_v0.3.0.md": (
        "Live verification v0.3.0: results and limits - musectl",
        (
            "What was run against muse.ai for musectl 0.3.0 on Windows 11, what was "
            "measured, and which items stay unverified."
        ),
    ),
    "LIVE_VERIFICATION_v0.5.0.md": (
        "Live verification v0.5.0: results and limits - musectl",
        (
            "Which musectl 0.5.0 commands ran against muse.ai on Windows 11, "
            "what was measured, and what stays unverified."
        ),
    ),
    "LIVE_VERIFICATION_v0.4.0.md": (
        "Live verification v0.4.0: results and limits - musectl",
        (
            "Which musectl 0.4.0 commands ran against muse.ai on Windows 11, "
            "what was measured, and what stays unverified."
        ),
    ),
    "FIRST_RUN.md": (
        "First run of musectl on macOS and Linux - musectl",
        (
            "What CI has run for musectl on macOS and Linux: wheel install, Chromium "
            "download, headless launch and offline tests, and what stays unverified."
        ),
    ),
    "ALTERNATIVES.md": (
        "Alternatives: musectl and other Meta Muse tools - musectl",
        (
            "Neutral comparison of musectl, muse-cli, muse2api, muse4ai and the "
            "official Meta Model API with published pricing and when each tool fits better."
        ),
    ),
    "CLAUDE_CODE.md": (
        "musectl with Claude Code: read-only first - musectl",
        (
            "Add the unofficial musectl MCP server to Claude Code read-only, "
            "withhold content reads, then opt in to Muse speech, image and "
            "video generation explicitly."
        ),
    ),
    "CODEX.md": (
        "musectl with Codex: read-only first - musectl",
        (
            "Add the unofficial musectl MCP server to Codex read-only, "
            "withhold content reads, then opt in to Muse speech, image and "
            "video generation explicitly."
        ),
    ),
    "CAPABILITIES.md": (
        "Capability summary: stable release and defaults - musectl",
        (
            "Version-specific musectl capability summary: stable release, "
            "canonical IDs, platform and client support, MCP defaults and "
            "verification status."
        ),
    ),
    "LIVE_VALIDATION_PLAN.md": (
        "Live validation plan: closing verification gaps - musectl",
        (
            "Release-pinned plan for fresh sign-in, playable text-to-video, "
            "quota before and after, Claude Code and Codex opt-in, and "
            "macOS and Linux live operation."
        ),
    ),
    "GEO_EVALUATION.md": (
        "Search and AI-answer evaluation - musectl",
        (
            "How musectl discoverability is measured: fixed queries, "
            "retrieval and identity metrics, synthetic results kept apart "
            "from actual engine runs."
        ),
    ),
    "reference/voice-list.md": (
        "Voice list: Muse text to speech aliases and styles - musectl",
        (
            "Tested and notable Meta Muse text to speech voice aliases, styles and IDs "
            "for musectl voice tts single-voice narration and multi-speaker dialogues."
        ),
    ),
}


def _normalize_dest_uri(src_uri: str, dest_uri: str) -> str:
    """Return a lowercase, hyphen-separated destination URI for a Markdown page."""
    if src_uri == "INDEX.md":
        return "index.html"
    if src_uri.endswith("/INDEX.md"):
        prefix = src_uri.removesuffix("/INDEX.md").lower().replace("_", "-")
        return f"{prefix}/index.html"
    return dest_uri.lower().replace("_", "-")


def on_files(files: Any, config: Any, **_: Any) -> Any:
    """Publish INDEX.md as the home page and normalize all page URLs to lowercase."""
    for file in files.documentation_pages():
        file.dest_uri = _normalize_dest_uri(file.src_uri, file.dest_uri)
        # Clear cached properties derived from dest_uri in case they were evaluated earlier.
        file.__dict__.pop("url", None)
        file.__dict__.pop("abs_dest_path", None)
    from mkdocs.structure.files import (
        File,
    )  # the tests import this module without MkDocs

    # Kept outside docs/, which the source distribution ships.
    files.append(
        File.generated(
            config,
            "javascripts/vendor/mermaid.min.js",
            abs_src_path=str(Path(__file__).parent / "vendor" / "mermaid.min.js"),
        )
    )
    return files


# The home page's taster: the recorded introduction, or until then a clip from the Voices page.
TASTERS = (
    (
        "intro.mp3",
        (
            ("Woman", "musectl created this voice. Isn't it amazing?"),
            (
                "Man",
                (
                    "Yes, it is! It is super powerful. Over a thousand voices at your "
                    "fingertips, for you to explore and build amazing things. Go check it "
                    "out. Have you installed it? Try it. You won't regret it!"
                ),
            ),
        ),
    ),
    (
        "boat.mp3",
        (
            ("Marcus", "Did the boat come back before dark?"),
            ("Elena", "It did, just as the wind dropped."),
        ),
    ),
)


def _taster() -> dict[str, Any] | None:
    for name, lines in TASTERS:
        if (DOCS / "assets" / "voices" / name).is_file():
            return {"src": f"assets/voices/{name}", "lines": lines}
    return None


def _play_button(command: str, name: str) -> str:
    """The sample button for a command, or nothing when no sample file exists."""
    match = re.search(r"--out-file (\S+\.mp3)", command)
    if not match or not (DOCS / "assets" / "voices" / match[1]).is_file():
        return ""
    return (
        f'<button type="button" class="nb-play" data-src="../assets/voices/{match[1]}" '
        f'aria-pressed="false" aria-label="Play the {html.escape(name)} sample">Play</button>'
    )


def _voice_table(match: re.Match[str]) -> str:
    """Give each voice two rows, so the command does not push the table sideways."""
    head, _rule, *rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in match[0].strip().splitlines()
    ]
    columns = len(head) - 1
    out = ["<table>", "<thead><tr>"]
    out += [f"<th>{html.escape(cell)}</th>" for cell in head[:-1]]
    out.append("</tr></thead>\n<tbody>")
    for *cells, command in rows:
        code = command.strip("`")
        first = [html.escape(cell) for cell in cells]
        first[0] += _play_button(code, cells[0])
        out.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in first) + "</tr>")
        out.append(
            f'<tr class="nb-voice-cmd"><td colspan="{columns}">'
            f"<pre><code>{html.escape(code)}</code></pre></td></tr>"
        )
    out.append("</tbody></table>")
    return "\n".join(out) + "\n"


def _voices_page(markdown: str) -> str:
    markdown = re.sub(
        r"^\|[^\n]*\| Command \|\n(?:\|[^\n]*\n)+",
        _voice_table,
        markdown,
        flags=re.MULTILINE,
    )

    def sample(match: re.Match[str]) -> str:
        button = _play_button(match[0], "dialogue")
        return f"{match[0]}\n\n{button}" if button else match[0]

    return re.sub(r"^```sh\n.*?^```$", sample, markdown, flags=re.MULTILINE | re.DOTALL)


def on_page_markdown(markdown: str, page: Any, **_: Any) -> str:
    """Inject per-page SEO title and description without touching docs/*.md."""
    entry = PAGE_METADATA.get(page.file.src_uri)
    if entry is not None:
        seo_title, description = entry
        page.meta["seo_title"] = seo_title
        page.meta["description"] = description
    elif page.file.src_uri.startswith("okf/"):  # its front matter has both
        page.meta["seo_title"] = f"{page.meta['title']} - musectl"
    # main.html replaces INDEX.md's body with the custom home layout, so keep it out of search.
    if page.file.src_uri == "INDEX.md":
        page.meta["search"] = {"exclude": True}
        page.meta["voice_clip"] = _taster()
    if page.file.src_uri == "VOICES.md":
        return _voices_page(markdown)
    return markdown


_PRE_OR_INLINE_CODE = re.compile(
    r"(<pre\b[^>]*>.*?</pre>)|(<code(?:\s+[^>]*)?>)([^<]+)(</code>)",
    re.DOTALL | re.IGNORECASE,
)


def _mark_short_inline_code(match: re.Match[str]) -> str:
    if match.group(1) is not None:
        return match.group(1)
    open_tag, inner, close_tag = match.group(2), match.group(3), match.group(4)
    text = html.unescape(inner)
    if len(text) > 28 or "-" not in text or any(ch.isspace() for ch in text):
        return match.group(0)
    if "nb-code-nowrap" in open_tag:
        return match.group(0)
    if "class=" in open_tag:
        open_tag = re.sub(
            r'class="([^"]*)"', r'class="\1 nb-code-nowrap"', open_tag, count=1
        )
    else:
        open_tag = open_tag[:-1] + ' class="nb-code-nowrap">'
    return f"{open_tag}{inner}{close_tag}"


def on_page_content(html_content: str, **_: Any) -> str:
    """Mark short hyphenated inline code tags at build time instead of in client JS."""
    return _PRE_OR_INLINE_CODE.sub(_mark_short_inline_code, html_content)


def on_post_build(config: Any, **_: Any) -> None:
    """Write the full Markdown for the pages exposed in site navigation."""
    pages: list[tuple[str, str]] = []

    def collect(items: Any) -> None:
        for item in items:
            if isinstance(item, dict):
                for label, child in item.items():
                    if isinstance(child, str):
                        pages.append((label, child))
                    else:
                        collect(child)
            elif isinstance(item, (list, tuple)):
                collect(item)

    collect(config.nav)
    sections = []
    for title, src_uri in pages:
        source = DOCS / src_uri
        markdown = source.read_text(encoding="utf-8").strip()
        dest_uri = _normalize_dest_uri(
            src_uri, src_uri.removesuffix(".md") + "/index.html"
        )
        url = urljoin(
            config.site_url,
            "" if dest_uri == "index.html" else dest_uri.removesuffix("index.html"),
        )
        sections.append(f"# {title}\n\n{url}\n\n{markdown}")
    output = Path(config.site_dir) / "llms-full.txt"
    output.write_text("\n\n---\n\n".join(sections) + "\n", encoding="utf-8")
