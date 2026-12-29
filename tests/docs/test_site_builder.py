"""Tests for the documentation site's interactive command builder."""

from __future__ import annotations

import base64
import functools
import http.server
import json
import re
import shlex
import shutil
import socketserver
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Route, expect

from musectl.adapters.output import FileOutput
from musectl.cli import build_parser
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem
from musectl.domain.requests import MediaRequest
from musectl.domain.script import MAX_SCRIPT_CHARS, ScriptIssue, check_script
from musectl.domain.speech import Speaker, SpeechRequest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
WEBSITE = ROOT / "website"
COMMANDS_JSON = DOCS / "javascripts" / "commands.json"
HOME_JS = DOCS / "javascripts" / "home.js"
HOME_CSS = DOCS / "stylesheets" / "home.css"
EXTRA_CSS = DOCS / "stylesheets" / "extra.css"
CSS_404 = DOCS / "stylesheets" / "404.css"
MAIN_HTML = WEBSITE / "overrides" / "main.html"
MKDOCS_YML = WEBSITE / "mkdocs.yml"
VOICE_LIST = DOCS / "reference" / "voice-list.md"

REAL_COMMANDS = {
    "assets/examples/bridge.webp": (
        'musectl image t2i "A stone bridge over a quiet river at dawn" --aspect 16:9'
    ),
    "assets/examples/lighthouse.webp": (
        "musectl image i2i "
        '"Add a small flag with exactly the colour of the second image on top of the lighthouse" '
        "--ref lighthouse.png --ref colour.png --aspect 9:16"
    ),
    "assets/clips/beach-sunset.mp4": (
        'musectl video t2v "Waves rolling onto a pebble beach at sunset" --aspect 16:9'
    ),
    "assets/clips/paper-lantern.mp4": (
        'musectl video t2v "A paper lantern rising into a night sky" --aspect 9:16'
    ),
    "assets/clips/mountain-clouds.mp4": (
        'musectl video t2v "Clouds drifting fast over a mountain ridge"'
    ),
}

EXPECTED_MODES = {
    "voice.tts",
    "image.t2i",
    "image.i2i",
    "video.t2v",
    "video.i2v",
    "video.r2v",
}


def _load_commands() -> dict:
    return json.loads(COMMANDS_JSON.read_text(encoding="utf-8"))


def _voice_list_entries() -> dict[str, str]:
    """Return {alias: style} parsed from docs/reference/voice-list.md."""
    entries: dict[str, str] = {}
    for line in VOICE_LIST.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 3 or cells[0] == "Alias" or set(cells[0]) <= {"-"}:
            continue
        alias = cells[0]
        style = cells[-1]
        entries[alias] = style
    return entries


def _compose_argvs(spec: dict, voices: list[dict]) -> list[list[str]]:
    """Compose every valid option and choice combination for one mode spec."""
    base = [spec["group"], spec["subcommand"]]
    cases: list[list[str]] = []

    if spec["group"] == "voice":
        # Every voice alias with inline text and --out-file / --out-dir / --json
        for voice in voices:
            cases.append([*base, spec["voiceFlag"], voice["alias"], "Hello world."])
        first_alias = voices[0]["alias"]
        second_alias = voices[1]["alias"]
        # --text-file with single voice, --out-file, --json
        cases.append(
            [
                *base,
                spec["textFileFlag"],
                "script.txt",
                spec["voiceFlag"],
                first_alias,
                spec["outFileFlag"],
                "speech.mp3",
                spec["jsonFlag"],
            ]
        )
        # Two-speaker mode with --out-dir and inline text
        cases.append(
            [
                *base,
                spec["speakerFlag"],
                f"Marcus={first_alias}",
                spec["speakerFlag"],
                f"Elena={second_alias}",
                spec["outDirFlag"],
                "out",
                "Marcus: Good morning.",
            ]
        )
        # Two-speaker mode with --text-file and --json
        cases.append(
            [
                *base,
                spec["textFileFlag"],
                "dialogue.txt",
                spec["speakerFlag"],
                f"Marcus={first_alias}",
                spec["speakerFlag"],
                f"Elena={second_alias}",
                spec["outFileFlag"],
                "dialogue.mp3",
                spec["jsonFlag"],
            ]
        )
        return cases

    ref_variants: list[list[str]] = [[]]
    if spec.get("refFlag"):
        ref_flag = spec["refFlag"]
        ref_variants = [
            [ref_flag, "photo.png"],
            [ref_flag, "lighthouse.png", ref_flag, "flag.png"],
        ]

    aspect_variants: list[list[str]] = [[]]
    for aspect in spec.get("aspects", []):
        aspect_variants.append(["--aspect", aspect])

    out_variants: list[list[str]] = [
        [],
        [spec["outDirFlag"], "outputs"],
        [spec["outFileFlag"], "output.out"],
    ]

    positionals = (
        ["photo.png", "The camera slowly pushes in"]
        if spec["positionals"] == ["image", "prompt"]
        else ["A quiet harbour at dawn"]
    )

    for refs in ref_variants:
        for aspect in aspect_variants:
            for out_opts in out_variants:
                for json_opts in ([], [spec["jsonFlag"]]):
                    cases.append(
                        [*base, *refs, *aspect, *out_opts, *json_opts, *positionals]
                    )
    return cases


def test_commands_table_matches_cli_contract() -> None:
    data = _load_commands()
    modes = data["modes"]
    assert set(modes) == EXPECTED_MODES
    assert modes["voice.tts"]["outDirFlag"] == "--out-dir"
    assert modes["image.t2i"]["outDirFlag"] == "--out"
    assert modes["image.i2i"]["outDirFlag"] == "--out"
    assert modes["video.t2v"]["outDirFlag"] == "--out-dir"
    assert modes["video.i2v"]["outDirFlag"] == "--out-dir"
    assert modes["video.r2v"]["outDirFlag"] == "--out-dir"
    assert modes["image.t2i"]["aspects"] == ["16:9", "9:16", "1:1"]
    assert modes["image.i2i"]["aspects"] == ["16:9", "9:16", "1:1"]
    assert modes["video.t2v"]["aspects"] == ["16:9", "9:16"]
    assert modes["video.r2v"]["aspects"] == ["16:9", "9:16"]
    assert modes["video.i2v"]["aspects"] == []


def test_every_mode_choice_and_option_parses_with_build_parser() -> None:
    data = _load_commands()
    parser = build_parser()
    voices = data["voices"]
    assert voices
    total = 0
    for mode_key, spec in data["modes"].items():
        argvs = _compose_argvs(spec, voices)
        assert argvs, mode_key
        for argv in argvs:
            total += 1
            parsed = parser.parse_args(argv)
            assert parsed.command == spec["group"]
    assert total >= 50


def test_every_starter_example_parses_with_build_parser() -> None:
    data = _load_commands()
    parser = build_parser()
    examples = data["examples"]
    assert len(examples) == 3
    for example in examples:
        spec = data["modes"][example["mode"]]
        argv = [spec["group"], spec["subcommand"]]
        for ref in example.get("refs", []):
            argv.extend([spec["refFlag"], ref])
        if example.get("aspect"):
            argv.extend(["--aspect", example["aspect"]])
        argv.append(example["prompt"])
        parsed = parser.parse_args(argv)
        assert parsed.command == spec["group"]


def test_every_picker_alias_appears_in_voice_list() -> None:
    data = _load_commands()
    listed = _voice_list_entries()
    assert listed
    voices = data["voices"]
    assert voices
    seen: set[str] = set()
    for entry in voices:
        alias = entry["alias"]
        style = entry["style"]
        assert alias not in seen, f"duplicate voice alias: {alias}"
        seen.add(alias)
        assert alias in listed, f"voice alias not in voice-list.md: {alias}"
        assert style == listed[alias], (
            f"style mismatch for {alias}: {style!r} != {listed[alias]!r}"
        )


def test_home_js_never_uses_inner_html() -> None:
    source = HOME_JS.read_text(encoding="utf-8")
    assert "innerHTML" not in source
    assert "outerHTML" not in source
    assert "insertAdjacentHTML" not in source


def test_home_css_has_no_gradients_or_external_requests() -> None:
    css = HOME_CSS.read_text(encoding="utf-8")
    assert not re.search(r"(linear|radial|conic)-gradient\s*\(", css, re.IGNORECASE)
    assert not re.search(r"url\s*\(\s*['\"]?https?://", css, re.IGNORECASE)
    assert "@import" not in css


def test_real_commands_parse_and_files_exist() -> None:
    data = _load_commands()
    parser = build_parser()
    found: dict[str, str] = {}

    for entry in data["examples"]:
        found[entry["file"]] = entry["command"]
        assert (DOCS / entry["file"]).is_file(), entry["file"]
        if entry.get("poster"):
            assert (DOCS / entry["poster"]).is_file(), entry["poster"]

    clips = data["videoClips"]
    assert set(clips) == {"16:9", "9:16", ""}
    for aspect, clip in clips.items():
        found[clip["file"]] = clip["command"]
        assert (DOCS / clip["file"]).is_file(), clip["file"]
        assert (DOCS / clip["poster"]).is_file(), clip["poster"]
        assert clip["aspect"] == aspect

    assert found == REAL_COMMANDS
    for file_path, command in found.items():
        tokens = shlex.split(command)
        assert tokens[0] == "musectl", file_path
        parsed = parser.parse_args(tokens[1:])
        assert parsed.command in {"image", "video"}, file_path

    raw_json = COMMANDS_JSON.read_text(encoding="utf-8")
    raw_html = MAIN_HTML.read_text(encoding="utf-8")
    for invented in (
        "Put the flag on the lighthouse",
        "flag.png",
        "Output from 0.2.0 live verification",
    ):
        assert invented not in raw_json
        assert invented not in raw_html


def test_output_modes_and_voice_pickers_use_native_radios_with_no_select() -> None:
    html = MAIN_HTML.read_text(encoding="utf-8")
    assert not re.search(r"<select\b", html), "no <select> element should remain"
    for attr in (
        "data-speech-out-mode",
        "data-image-out-mode",
        "data-video-out-mode",
    ):
        radios = re.findall(rf'<input\b[^>]*type="radio"[^>]*{attr}', html)
        assert len(radios) == 3, f"expected 3 radio inputs for {attr}"

    for attr in ("data-speech-voice", "data-speech-sp1-voice", "data-speech-sp2-voice"):
        assert re.search(rf'<details\b[^>]*class="nb-voice-picker"[^>]*{attr}', html), (
            f"missing <details> voice picker for {attr}"
        )

    css = HOME_CSS.read_text(encoding="utf-8")
    assert "base-select" not in css
    assert "::picker(select)" not in css
    assert ".nb-voice-summary" in css
    assert ".nb-voice-menu" in css

    js = HOME_JS.read_text(encoding="utf-8")
    assert "populateVoicePicker" in js
    assert 'radio.type = "radio"' in js


def test_overview_uses_full_size_stills_and_beach_clip() -> None:
    html = MAIN_HTML.read_text(encoding="utf-8")
    assert "assets/examples/bridge.webp" in html
    assert "assets/examples/lighthouse.webp" in html
    assert "assets/examples.webp" not in html
    assert re.search(
        r"<video\b[^>]*assets/clips/beach-sunset\.mp4[^>]*>", html, re.DOTALL
    )


def test_video_card_has_real_clips_with_required_attributes() -> None:
    html = MAIN_HTML.read_text(encoding="utf-8")
    assert "Generated with Muse, scaled for the web" in html
    for stem in ("beach-sunset", "paper-lantern", "mountain-clouds"):
        match = re.search(
            rf"<video\b[^>]*assets/clips/{stem}\.mp4[^>]*>", html, re.DOTALL
        )
        assert match, f"missing <video> for {stem}.mp4"
        tag = match.group(0)
        assert f"assets/clips/{stem}.webp" in tag
        for attr in ("muted", "playsinline", 'preload="none"', "loop", "controls"):
            assert attr in tag, f"missing {attr} on {stem} video"


def test_mkdocs_disables_navigation_top() -> None:
    yml = MKDOCS_YML.read_text(encoding="utf-8")
    assert "navigation.top" not in yml


def test_mkdocs_nav_grouped_into_start_use_reference() -> None:
    yml = MKDOCS_YML.read_text(encoding="utf-8")
    nav_section = yml.split("\nnav:\n", 1)[1].split("\nplugins:\n", 1)[0]
    expected = [
        "  - Start:",
        "      - Introduction: INDEX.md",
        "      - Authentication: AUTHENTICATION.md",
        "  - Use:",
        "      - Muse commands: USAGE.md",
        "      - Recipes: RECIPES.md",
        "      - MCP server: MCP.md",
        "      - Claude Code: CLAUDE_CODE.md",
        "      - Codex: CODEX.md",
        "      - Capability summary: CAPABILITIES.md",
        "      - Error envelope: problems.md",
        "  - Reference:",
        "      - Voices: VOICES.md",
        "      - Architecture: ARCHITECTURE.md",
        "      - Configuration: CONFIGURATION.md",
        "      - Development: DEVELOPMENT.md",
        "      - Security: SECURITY.md",
        "      - Privacy: PRIVACY.md",
        "      - Engine rules: ENGINE_RULES.md",
        "      - Alternatives: ALTERNATIVES.md",
        "      - First run: FIRST_RUN.md",
        "      - Live verification: LIVE_VERIFICATION.md",
        "      - Live verification v0.5.0: LIVE_VERIFICATION_v0.5.0.md",
        "      - Live verification v0.4.0: LIVE_VERIFICATION_v0.4.0.md",
        "      - Live verification v0.3.0: LIVE_VERIFICATION_v0.3.0.md",
        "      - Live verification v0.2.0: LIVE_VERIFICATION_v0.2.0.md",
        "      - Live validation plan: LIVE_VALIDATION_PLAN.md",
        "      - Search and AI-answer evaluation: GEO_EVALUATION.md",
    ]
    assert [line for line in nav_section.splitlines() if line.strip()] == expected


def test_home_css_does_not_duplicate_extra_css_tokens() -> None:
    extra_tokens = set(
        re.findall(r"(--nb-[a-z0-9-]+)\s*:", EXTRA_CSS.read_text(encoding="utf-8"))
    )
    home_tokens = set(
        re.findall(r"(--nb-[a-z0-9-]+)\s*:", HOME_CSS.read_text(encoding="utf-8"))
    )
    duplicated = extra_tokens & home_tokens
    assert not duplicated, f"duplicated --nb-* tokens in home.css: {sorted(duplicated)}"


def test_speech_script_checks_in_commands_json_match_domain() -> None:
    data = _load_commands()
    checks = data["scriptChecks"]
    assert checks["maxChars"] == MAX_SCRIPT_CHARS
    flag_map = {"i": re.IGNORECASE, "m": re.MULTILINE}
    rules = {}
    for rule in checks["rules"]:
        flags = 0
        for ch in rule.get("flags", ""):
            flags |= flag_map[ch]
        rules[rule["id"]] = re.compile(rule["pattern"], flags)
    assert set(rules) == {"digits", "currency", "link", "tags", "markdown"}

    checked_issues = {
        ScriptIssue.DIGITS,
        ScriptIssue.CURRENCY,
        ScriptIssue.LINK,
        ScriptIssue.TAGS,
        ScriptIssue.MARKDOWN,
        ScriptIssue.TOO_LONG,
    }
    samples = [
        "The harbour lights came on one after another.",
        "I have 3 cats",
        "Costs $5 today",
        "Save 10% now",
        "Price is €9",
        "Total £4",
        "Fee ¥100",
        "Cost ₫500",
        "Visit https://example.com today",
        "Write to user@example.com soon",
        "[whispers] hello there",
        "<pause> good evening",
        "{beat} welcome",
        "Say **bold** words",
        "Use `inline` code",
        "# Heading line",
        "- bullet item",
        "a" * MAX_SCRIPT_CHARS,
        "a" * (MAX_SCRIPT_CHARS + 1),
    ]
    for sample in samples:
        domain_hit = bool(check_script(sample) & checked_issues)
        js_hit = len(sample) > checks["maxChars"] or any(
            rx.search(sample) for rx in rules.values()
        )
        assert js_hit == domain_hit, f"mismatch for {sample[:40]!r}"


def test_overview_drops_honesty_note_and_example_arrows_and_has_short_height_rule() -> (
    None
):
    html = MAIN_HTML.read_text(encoding="utf-8")
    css = HOME_CSS.read_text(encoding="utf-8")
    assert "nb-honesty-note" not in html
    assert "nb-example-arrows" not in html
    assert "data-nb-example-step" not in html
    assert "max-height:" in css


def test_quick_start_shown_text_matches_copied_and_parses() -> None:
    html = MAIN_HTML.read_text(encoding="utf-8")
    parser = build_parser()
    qs_section = html.split('id="quick-start"')[1].split("</section>")[0]
    steps = re.findall(
        r'<div class="nb-step-cmd">\s*<code>([^<]+)</code>\s*'
        r'<button[^>]*data-nb-copy-static="([^"]+)"',
        qs_section,
        re.DOTALL,
    )
    assert len(steps) == 4
    for shown_raw, copied_raw in steps:
        shown = shown_raw.replace("&amp;", "&").replace("&quot;", '"').strip()
        copied = copied_raw.replace("&amp;", "&").replace("&quot;", '"').strip()
        assert shown == copied, f"shown != copied: {shown!r} vs {copied!r}"
        assert "&&" not in shown, f"PowerShell 5.1 rejects &&: {shown!r}"
        if shown.startswith("musectl "):
            parsed = parser.parse_args(shlex.split(shown)[1:])
            assert parsed.command


def test_home_page_does_not_append_page_content() -> None:
    html = MAIN_HTML.read_text(encoding="utf-8")
    assert "{{ page.content }}" not in html
    assert "nb-docs-index" not in html


def test_docs_overrides_brand_disclaimer_and_no_github_api_fetch() -> None:
    partials = WEBSITE / "overrides" / "partials"
    source_html = (partials / "source.html").read_text(encoding="utf-8")
    assert "config.repo_url" in source_html
    assert 'data-md-component="source"' not in source_html

    logo_html = (partials / "logo.html").read_text(encoding="utf-8")
    assert 'd="M10 21V11L16 17L22 11V21" fill="none"' in logo_html

    main_html = MAIN_HTML.read_text(encoding="utf-8")
    assert '{% include "partials/logo.html" %}' in main_html
    assert "M10 21V11L16 17L22 11V21" not in main_html

    favicon_svg = (DOCS / "assets" / "favicon.svg").read_text(encoding="utf-8")
    assert 'd="M10 21V11L16 17L22 11V21" fill="none"' in favicon_svg
    assert "favicon: assets/favicon.svg" in MKDOCS_YML.read_text(encoding="utf-8")

    header_html = (partials / "header.html").read_text(encoding="utf-8")
    assert "Not affiliated with Meta" in header_html
    assert "md-header__alias" in header_html
    assert "mctl" in header_html

    extra_css = EXTRA_CSS.read_text(encoding="utf-8")
    assert ".md-footer__link--prev .md-footer__title" in extra_css


def test_speech_waveform_runs_once_and_two_speaker_hint_not_duplicated() -> None:
    css = HOME_CSS.read_text(encoding="utf-8")
    wave_block = css.split(".nb-card-speech.is-active .nb-wave-bar")[1].split(
        "@keyframes"
    )[0]
    assert "infinite" not in wave_block

    html = MAIN_HTML.read_text(encoding="utf-8")
    js = HOME_JS.read_text(encoding="utf-8")
    assert (html + js).count("Name: (for example") == 1


def test_overview_media_icons_animate_once_under_900ms_transform_and_opacity_only() -> (
    None
):
    html = MAIN_HTML.read_text(encoding="utf-8")
    for cls in (
        "nb-ico-wave-1",
        "nb-ico-wave-2",
        "nb-ico-wave-3",
        "nb-ico-sun",
        "nb-ico-hill-back",
        "nb-ico-hill-front",
        "nb-ico-film-strip",
    ):
        assert cls in html, f"missing animated SVG part {cls}"

    css = HOME_CSS.read_text(encoding="utf-8")
    block = css.split("/* Overview media icon micro-animations")[1].split(
        ".nb-media-meta"
    )[0]
    assert "infinite" not in block
    for anim in re.findall(
        r"animation:\s*[\w-]+\s+([\d.]+)s\s+[^;]+?\s+([\d.]+)s\s+1\s+both", block
    ):
        total_ms = (float(anim[0]) + float(anim[1])) * 1000
        assert total_ms < 900, f"overview icon animation {total_ms}ms >= 900ms"
    for kf in re.findall(r"@keyframes nb-ico-[^{]+\{(.*?)\n\}", block, re.DOTALL):
        props = set(re.findall(r"([a-z-]+)\s*:", kf))
        assert props <= {"opacity", "transform"}, f"disallowed properties: {props}"


def test_dead_code_removed() -> None:
    extra_css = EXTRA_CSS.read_text(encoding="utf-8")
    home_css = HOME_CSS.read_text(encoding="utf-8")
    html = MAIN_HTML.read_text(encoding="utf-8")
    js = HOME_JS.read_text(encoding="utf-8")

    assert "--nb-dots-dense" not in extra_css
    assert ".md-tabs__link--active" not in extra_css
    assert ".md-button--primary" not in extra_css
    assert (
        len(re.findall(r"\.md-header\s+\.md-source__repository\s*\{", extra_css)) == 1
    )
    assert ".md-top" not in extra_css
    assert ".md-top" not in home_css

    for attr in (
        "data-nb-dock",
        "data-nb-examples",
        "data-nb-copy-source",
        "data-image-ref-input",
        "data-video-ref-input",
    ):
        assert attr not in html
        assert attr not in js


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


class _ReusableServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    request_queue_size = 128  # Windows refuses what does not fit; a browser opens many
    allow_reuse_address = True


@pytest.fixture(scope="module")
def site_origin(built_site: Path) -> Iterator[str]:
    handler = functools.partial(_QuietHandler, directory=str(built_site))
    server = _ReusableServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_focus_highlight_uses_ink_ring_and_field_shadow_without_orange_outline(
    browser: Browser, site_origin: str
) -> None:
    orange_rgb = "rgb(255, 138, 61)"

    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    try:
        page.goto(f"{site_origin}/", wait_until="networkidle")
        page.locator("#nb-tab-speech").click()
        # Scroll-linked animations (the reading-progress bar) never finish.
        page.evaluate(
            "() => Promise.all(document.getAnimations()"
            ".filter(a => a.timeline === document.timeline).map(a => a.finished))"
        )
        # Switch input modality to keyboard so Chromium applies :focus-visible on buttons
        page.keyboard.press("Tab")

        field = page.locator("#nb-speech-out-val")
        button = page.locator(".nb-deck-step").first

        for scheme, expected_ink in (
            ("default", "rgb(0, 0, 0)"),
            ("slate", "rgb(239, 239, 232)"),
        ):
            page.evaluate(
                "(s) => document.body.setAttribute('data-md-color-scheme', s)", scheme
            )
            page.evaluate("() => document.activeElement?.blur()")

            before_box = field.bounding_box()
            before_style = field.evaluate(
                "el => ({ bg: getComputedStyle(el).backgroundColor, shadow: getComputedStyle(el).boxShadow })"
            )

            field.focus()
            after_box = field.bounding_box()
            field_style = field.evaluate(
                """el => {
                    const cs = getComputedStyle(el);
                    return {
                        matches: el.matches(':focus-visible'),
                        outlineStyle: cs.outlineStyle,
                        outlineWidth: cs.outlineWidth,
                        outlineColor: cs.outlineColor,
                        bg: cs.backgroundColor,
                        shadow: cs.boxShadow,
                    };
                }"""
            )
            assert field_style["matches"], f"field not :focus-visible in {scheme}"
            assert field_style["outlineColor"] != orange_rgb
            assert (
                field_style["outlineStyle"] == "none"
                or field_style["outlineWidth"] == "0px"
            ), f"text field should have no ring in {scheme}: {field_style}"
            assert field_style["shadow"] != before_style["shadow"], (
                f"text field shadow did not grow in {scheme}: {field_style['shadow']}"
            )
            assert "5px 5px 0px" in field_style["shadow"], (
                f"expected 5px 5px 0 shadow in {scheme}, got {field_style['shadow']}"
            )
            assert expected_ink in field_style["shadow"], (
                f"expected ink {expected_ink} in shadow in {scheme}, got {field_style['shadow']}"
            )
            assert field_style["bg"] != before_style["bg"], (
                f"text field background did not shift to faint lime in {scheme}"
            )
            assert before_box == after_box, (
                f"focusing text field shifted layout in {scheme}: {before_box} vs {after_box}"
            )

            # Focus button via keyboard modality
            page.keyboard.press("Tab")
            button.focus()
            btn_style = button.evaluate(
                """el => {
                    const cs = getComputedStyle(el);
                    return {
                        matches: el.matches(':focus-visible'),
                        outlineStyle: cs.outlineStyle,
                        outlineWidth: cs.outlineWidth,
                        outlineColor: cs.outlineColor,
                    };
                }"""
            )
            assert btn_style["matches"], f"button not :focus-visible in {scheme}"
            assert btn_style["outlineColor"] != orange_rgb
            assert btn_style["outlineStyle"] == "solid"
            assert btn_style["outlineWidth"] == "3px"
            assert btn_style["outlineColor"] == expected_ink, (
                f"expected ink {expected_ink} on button in {scheme}, got {btn_style['outlineColor']}"
            )
    finally:
        context.close()

    # Static CSS contract: shared focus tokens, forced-colors support, no orange outlines
    extra_css = EXTRA_CSS.read_text(encoding="utf-8")
    home_css = HOME_CSS.read_text(encoding="utf-8")
    css_404 = CSS_404.read_text(encoding="utf-8")
    assert "--nb-focus-ring-color:" in extra_css
    assert "--nb-focus-field-shadow:" in extra_css
    assert "forced-colors: active" in extra_css
    for name, css in (
        ("extra.css", extra_css),
        ("home.css", home_css),
        ("404.css", css_404),
    ):
        assert not re.search(r"outline\s*:[^;]*--nb-orange", css), (
            f"orange focus outline still present in {name}"
        )


def _pwsh_parse_command(command: str) -> dict:
    """Parse a PowerShell command string with pwsh's AST parser without executing it."""
    pwsh = shutil.which("pwsh")
    assert pwsh is not None, "pwsh is required for PowerShell AST parsing check"
    b64 = base64.b64encode(command.encode("utf-8")).decode("ascii")
    script = (
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false);"
        f"$cmd = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}'));"
        "$tokens = $null; $errors = $null;"
        "$ast = [System.Management.Automation.Language.Parser]::ParseInput("
        "$cmd, [ref]$tokens, [ref]$errors);"
        "$cmds = @($ast.FindAll({ $args[0] -is [System.Management.Automation.Language.CommandAst] }, $true));"
        "$elems = @();"
        "$splatted = @();"
        "if ($cmds.Count -ge 1) {"
        "  foreach ($el in $cmds[0].CommandElements) {"
        "    if ($el -is [System.Management.Automation.Language.VariableExpressionAst] -and $el.Splatted) {"
        "      $splatted += $el.Extent.Text"
        "    }"
        "    try { $elems += $el.SafeGetValue() } catch { $elems += $el.Extent.Text }"
        "  }"
        "}"
        "@{ errors = @($errors | ForEach-Object { $_.Message });"
        "   cmdCount = $cmds.Count;"
        "   elements = $elems;"
        "   splatted = $splatted } | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        [pwsh, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(proc.stdout)


def _run_harmless_arg_echo(shell_exe: str, built_command: str) -> list[str]:
    """Replace leading 'musectl' with a harmless Python arg-echo and capture sys.argv[1:]."""
    assert built_command.startswith("musectl ")
    rest = built_command[len("musectl ") :]
    py_quoted = "'" + sys.executable.replace("'", "''") + "'"
    helper = "import json, sys; print(json.dumps(sys.argv[1:]))"
    ps_line = f"& {py_quoted} -c '{helper}' {rest}"
    encoded = base64.b64encode(ps_line.encode("utf-16-le")).decode("ascii")
    proc = subprocess.run(
        [shell_exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(proc.stdout.strip())


def test_pwsh_quoting_escapes_curly_single_quotes_without_command_injection(
    browser: Browser, site_origin: str
) -> None:
    if shutil.which("pwsh") is None:
        pytest.skip("pwsh not installed")

    context = browser.new_context(
        viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
    )
    page = context.new_page()
    try:
        page.goto(f"{site_origin}/", wait_until="networkidle")
        page.locator("#nb-tab-image").click()
        page.locator('#nb-panel-image [data-nb-shell="pwsh"]').click()

        prompt_el = page.locator("#nb-image-prompt")
        out_el = page.locator('[data-nb-cmd-output="image"]')

        samples = [
            "it\u2019s dusk",
            "x\u2019; echo pwned",
            "a \u2018b\u2019 \u201ac\u201b d",
        ]
        for sample in samples:
            prompt_el.fill(sample)
            cmd = out_el.text_content() or ""
            assert cmd.startswith("musectl image t2i "), cmd
            parsed = _pwsh_parse_command(cmd)
            assert parsed["errors"] == [], f"pwsh parse errors for {sample!r}: {parsed}"
            assert parsed["cmdCount"] == 1, f"command injection for {sample!r}: {cmd!r}"
            assert parsed["elements"][-1] == sample, (
                f"value mismatch for {sample!r}: {parsed['elements']}"
            )
    finally:
        context.close()


def test_pwsh_embedded_double_quotes_safe_in_powershell_51_and_7_or_refused(
    browser: Browser, site_origin: str
) -> None:
    shells = [
        exe
        for name in ("powershell", "pwsh")
        if (exe := shutil.which(name)) is not None
    ]
    if not shells:
        pytest.skip("neither powershell nor pwsh installed")

    context = browser.new_context(
        viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
    )
    page = context.new_page()
    try:
        page.goto(f"{site_origin}/", wait_until="networkidle")
        page.locator("#nb-tab-image").click()
        page.locator('#nb-panel-image [data-nb-shell="pwsh"]').click()

        prompt_el = page.locator("#nb-image-prompt")
        out_el = page.locator('[data-nb-cmd-output="image"]')
        warn_el = page.locator('[data-nb-cmd-warn="image"]')
        copy_btn = page.locator('[data-nb-copy-card="image"]')

        tricky = 'say "hello world" now'
        prompt_el.fill(tricky)
        cmd = (out_el.text_content() or "").strip()
        if cmd:
            for exe in shells:
                received = _run_harmless_arg_echo(exe, cmd)
                assert received == ["image", "t2i", "--aspect", "16:9", tricky], (
                    f"{exe} mangled {cmd!r} into {received!r}"
                )
        else:
            assert warn_el.is_visible()
            assert "5.1" in (warn_el.text_content() or "") or "double quote" in (
                (warn_el.text_content() or "").lower()
            )
            assert copy_btn.is_disabled()

        # Safe prompt with curly apostrophe passes identically in both powershell 5.1 and pwsh 7
        safe_prompt = "it\u2019s dusk at the pier"
        prompt_el.fill(safe_prompt)
        safe_cmd = (out_el.text_content() or "").strip()
        assert safe_cmd.startswith("musectl image t2i ")
        for exe in shells:
            received = _run_harmless_arg_echo(exe, safe_cmd)
            assert received == ["image", "t2i", "--aspect", "16:9", safe_prompt], (
                f"{exe} altered safe command {safe_cmd!r} into {received!r}"
            )
    finally:
        context.close()


def test_output_paths_refuse_leading_dash(browser: Browser, site_origin: str) -> None:
    context = browser.new_context(
        viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
    )
    page = context.new_page()
    try:
        page.goto(f"{site_origin}/", wait_until="networkidle")

        # Speech --out-file
        page.locator("#nb-tab-speech").click()
        page.locator("#nb-speech-out-val").fill("-x.mp3")
        assert page.locator('[data-nb-cmd-warn="speech"]').is_visible()
        assert (
            page.locator('[data-nb-cmd-output="speech"]').text_content() or ""
        ) == ""
        assert page.locator('[data-nb-copy-card="speech"]').is_disabled()

        # Image --out-file
        page.locator("#nb-tab-image").click()
        page.locator('#nb-panel-image input[data-image-out-mode][value="file"]').check(
            force=True
        )
        page.locator("#nb-image-out-val").fill("-x.webp")
        assert page.locator('[data-nb-cmd-warn="image"]').is_visible()
        assert (page.locator('[data-nb-cmd-output="image"]').text_content() or "") == ""
        assert page.locator('[data-nb-copy-card="image"]').is_disabled()

        # Video --out-dir
        page.locator("#nb-tab-video").click()
        page.locator('#nb-panel-video input[data-video-out-mode][value="dir"]').check(
            force=True
        )
        page.locator("#nb-video-out-val").fill("-clips")
        assert page.locator('[data-nb-cmd-warn="video"]').is_visible()
        assert (page.locator('[data-nb-cmd-output="video"]').text_content() or "") == ""
        assert page.locator('[data-nb-copy-card="video"]').is_disabled()
    finally:
        context.close()


def test_at_prefixed_values_are_quoted_to_prevent_pwsh_splatting(
    browser: Browser, site_origin: str
) -> None:
    context = browser.new_context(
        viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
    )
    page = context.new_page()
    try:
        page.goto(f"{site_origin}/", wait_until="networkidle")
        page.locator("#nb-tab-speech").click()
        page.locator('#nb-panel-speech [data-nb-shell="pwsh"]').click()
        page.locator("#nb-speech-out-val").fill("@out.mp3")

        cmd = (
            page.locator('[data-nb-cmd-output="speech"]').text_content() or ""
        ).strip()
        assert "'@out.mp3'" in cmd, f"@-prefixed value left unquoted: {cmd!r}"
        if shutil.which("pwsh") is not None:
            parsed = _pwsh_parse_command(cmd)
            assert parsed["errors"] == []
            assert parsed["splatted"] == [], f"PowerShell splatted @ value: {parsed}"
            assert "@out.mp3" in parsed["elements"]
            build_parser().parse_args(parsed["elements"][1:])
    finally:
        context.close()


def test_speech_builder_enforces_cli_domain_speech_rules(
    browser: Browser, site_origin: str
) -> None:
    context = browser.new_context(
        viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
    )
    page = context.new_page()
    try:
        page.goto(f"{site_origin}/", wait_until="networkidle")
        page.locator("#nb-tab-speech").click()

        text_el = page.locator("#nb-speech-text")
        out_el = page.locator('[data-nb-cmd-output="speech"]')
        warn_el = page.locator('[data-nb-cmd-warn="speech"]')
        copy_btn = page.locator('[data-nb-copy-card="speech"]')

        # Single-voice invalid inputs refused by SpeechRequest
        invalid_single = [
            "Visit https://example.com today.",
            "Write to person@example.com soon.",
            "Hello \U0001f642 world.",
            "Say **bold** words.",
            "Use `inline` code.",
            "Fish &amp; chips.",
            "STOP NOW please.",
            "Marcus: Hello there.",
        ]
        for bad in invalid_single:
            with pytest.raises(MuseProblem):
                SpeechRequest(text=bad, voice="Helio")
            text_el.fill(bad)
            assert warn_el.is_visible(), (
                f"builder accepted invalid speech {bad!r}: {out_el.text_content()!r}"
            )
            assert (out_el.text_content() or "") == ""
            assert copy_btn.is_disabled()

        # Two-speaker mode: renamed speaker missing from script must be refused
        page.locator('[data-speech-voice-mode="dialogue"]').click()
        text_el.fill("Marcus: The harbour lights are on.\nElena: Right on time.")
        assert not warn_el.is_visible()
        assert (out_el.text_content() or "").startswith("musectl voice tts ")

        page.locator("#nb-sp1-name").fill("Sam")
        assert warn_el.is_visible(), (
            f"builder allowed renamed speaker missing from script: {out_el.text_content()!r}"
        )
        assert (out_el.text_content() or "") == ""
        assert copy_btn.is_disabled()

        # Updating script to match renamed speaker makes it valid again
        valid_dialogue = "Sam: The harbour lights are on.\nElena: Right on time."
        SpeechRequest(
            text=valid_dialogue,
            speakers=(Speaker("Sam", "Helio"), Speaker("Elena", "Calming Shawl")),
        )
        text_el.fill(valid_dialogue)
        assert not warn_el.is_visible()
        assert (out_el.text_content() or "").startswith("musectl voice tts ")

        # Punctuation-only turn must be refused
        text_el.fill("Sam: ...\nElena: Right on time.")
        assert warn_el.is_visible()
        assert copy_btn.is_disabled()

        # Duplicate speaker names must be refused
        text_el.fill("Sam: Hello.\nSam: Hi.")
        page.locator("#nb-sp2-name").fill("Sam")
        assert warn_el.is_visible()
        assert copy_btn.is_disabled()
    finally:
        context.close()


def test_no_leftover_website_check_scripts() -> None:
    assert not (WEBSITE / "check_controls.py").exists()


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_copy_buttons_burst_confetti_for_install_and_emoji_elsewhere(
    browser: Browser, site_origin: str, motion: str
) -> None:
    page = browser.new_page(reduced_motion=motion)  # type: ignore[arg-type]
    try:

        def burst(selector: str) -> list[str]:
            # Pieces remove themselves after about a second, so record them as they appear.
            page.evaluate("""() => {
              document.querySelectorAll('.nb-burst').forEach((e) => e.remove());
              window.nbBursts = [];
              window.nbWatch?.disconnect();
              window.nbWatch = new MutationObserver((changes) => changes.forEach(
                (change) => change.addedNodes.forEach((node) => {
                  if (node.classList?.contains('nb-burst')) window.nbBursts.push(node.textContent);
                })));
              window.nbWatch.observe(document.body, { childList: true });
            }""")
            page.locator(selector).first.click()
            return page.evaluate("() => window.nbBursts")

        page.goto(f"{site_origin}/")
        install = burst('.nb-step-copy[data-nb-copy-static*="/install."]')
        step = burst('.nb-step-copy[data-nb-copy-static="musectl auth login"]')
        again = burst('.nb-step-copy[data-nb-copy-static="musectl auth login"]')
        page.goto(f"{site_origin}/voices/")
        code = burst('.md-content button[data-md-type="copy"]')

        if motion == "reduce":
            assert install == step == again == code == []
            return
        assert len(install) >= 30
        assert not any(install)
        for pieces in (step, again, code):
            assert len(pieces) >= 10
            assert all(pieces)
        assert set(step) != set(again)  # each click brings the next set
        page.wait_for_selector(".nb-burst", state="detached", timeout=4000)
    finally:
        page.close()


def test_load_prompt_answers_even_when_the_builder_already_holds_it(
    browser: Browser, site_origin: str
) -> None:
    page = browser.new_page()
    try:
        page.goto(f"{site_origin}/")
        page.locator("#nb-tab-video").click()
        button = page.locator("[data-video-clip-load]")
        prompt = page.locator("[data-video-prompt]")
        shown = prompt.input_value()

        button.click()

        assert button.text_content() == "Loaded!"
        assert "nb-flash" in (prompt.get_attribute("class") or "")
        assert prompt.input_value() == shown
        page.wait_for_function(
            "() => document.querySelector('[data-video-clip-load]').textContent === 'Load prompt'"
        )

        prompt.fill("something else")
        button.click()
        assert prompt.input_value() == shown
    finally:
        page.close()


def test_run_history_shows_one_sample_at_a_time(
    browser: Browser, site_origin: str
) -> None:
    page = browser.new_page(viewport={"width": 390, "height": 844})
    try:
        page.goto(f"{site_origin}/")
        panels = page.locator("[data-nb-history-panel]")
        visible = page.locator("[data-nb-history-panel]:visible")
        assert panels.count() == 3
        assert visible.get_attribute("data-nb-history-panel") == "all"

        for name in ("failed", "json", "all"):
            tab = page.locator(f'[data-nb-history-tab="{name}"]')
            tab.click()
            assert tab.get_attribute("aria-pressed") == "true"
            assert visible.get_attribute("data-nb-history-panel") == name
        assert page.evaluate(
            "() => document.documentElement.scrollWidth <= window.innerWidth"
        )
    finally:
        page.close()


@pytest.mark.parametrize("height", [900, 680])
def test_hovered_tab_rises_without_leaving_a_gap(
    browser: Browser, site_origin: str, height: int
) -> None:
    page = browser.new_page(viewport={"width": 1280, "height": height})
    try:
        page.goto(f"{site_origin}/")
        rail = page.locator(".nb-tab-rail")
        for tab in page.locator('.nb-tab[aria-selected="false"]').all():
            page.mouse.move(0, 0)
            page.wait_for_timeout(200)
            rest, rail_rest = tab.bounding_box(), rail.bounding_box()
            tab.hover()
            page.wait_for_timeout(200)
            over, rail_over = tab.bounding_box(), rail.bounding_box()
            assert rest
            assert over
            assert rail_rest
            assert rail_over
            assert over["y"] <= rest["y"] - 1
            assert over["y"] + over["height"] == pytest.approx(
                rest["y"] + rest["height"], abs=0.5
            )
            assert rail_over == rail_rest
    finally:
        page.close()


@pytest.mark.parametrize("width", [320, 500])
def test_the_tab_grid_does_not_touch_the_card_below_it(
    browser: Browser, site_origin: str, width: int
) -> None:
    page = browser.new_page(viewport={"width": width, "height": 700})
    try:
        page.goto(f"{site_origin}/")
        rail = page.locator(".nb-tab-rail").bounding_box()
        panel = page.locator("#nb-panel-overview").bounding_box()
        assert rail
        assert panel
        assert panel["y"] - (rail["y"] + rail["height"]) >= 10
    finally:
        page.close()


_LAYOUT = """() => ['.nb-tab-rail', '#nb-panel-overview', '#nb-panel-speech',
  '#nb-panel-image', '.nb-deck-nav', '[data-nb-history-panel="failed"]'].map(s => {
    const r = document.querySelector(s).getBoundingClientRect();
    return [s, Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)];
  })"""


def test_layout_is_final_before_the_home_script_arrives(
    browser: Browser, site_origin: str
) -> None:
    page = browser.new_page(viewport={"width": 1350, "height": 803})
    held: list[Route] = []
    try:
        page.route("**/javascripts/home.js", lambda route: held.append(route))
        page.goto(f"{site_origin}/", wait_until="commit")
        # Deferred scripts wait for home.js, so "interactive" means all is parsed.
        page.wait_for_function("() => document.readyState === 'interactive'")
        # fonts.ready can resolve before the first layout has asked for the font.
        page.wait_for_function(
            "() => document.fonts.load('16px \"Bricolage Grotesque\"')"
            ".then(faces => faces.length > 0)"
        )
        assert page.locator(".nb-js-ready").count() == 0
        before = page.evaluate(_LAYOUT)
        held[0].continue_()
        page.wait_for_selector(".nb-js-ready")
        page.wait_for_load_state("load")
        assert page.evaluate(_LAYOUT) == before
    finally:
        page.close()


def _follow(page: Page, selector: str, url: str) -> None:
    """Click through without a reload: the marker dies with a full page load."""
    page.evaluate("() => { window.nbSamePage = true; }")
    page.locator(selector).first.click()
    page.wait_for_url(url, wait_until="commit")
    assert page.evaluate("() => window.nbSamePage === true"), "the page reloaded"


# One click on the deck's step button: the card it lands on and the animations it starts.
_STEP = """() => {
  const animate = Element.prototype.animate;
  let started = 0;
  Element.prototype.animate = function (...args) {
    started += 1;
    return animate.apply(this, args);
  };
  document.querySelector('[data-nb-step="1"]').click();
  Element.prototype.animate = animate;
  return [document.querySelector('[role="tab"][aria-selected="true"]').dataset.nbTab,
          started];
}"""
_SCHEME = "() => document.body.getAttribute('data-md-color-scheme')"


def _use_home(page: Page) -> list[object]:
    """A step, a tab, a copy button and the theme toggle, each answering once."""
    page.locator(".md-container .nb-js-ready").wait_for(timeout=5000)
    step = page.evaluate(_STEP)
    page.locator("#nb-tab-image").click()
    assert page.locator("#nb-panel-image").is_visible()
    assert not page.locator("#nb-panel-speech").is_visible()
    copy = page.locator(".nb-step-copy").first
    copy.click()
    page.wait_for_function(
        "() => document.querySelector('.nb-step-copy').textContent === 'Copied!'"
    )
    scheme = page.evaluate(_SCHEME)
    page.locator("[data-nb-theme-toggle]").click()
    assert page.evaluate(_SCHEME) != scheme
    return step


# Instant navigation only takes over for URLs the sitemap lists: the published ones.
_PUBLISHED = "https://ffroliva.github.io"
_SITE = f"{_PUBLISHED}/musectl/"


def _published(
    browser: Browser, built_site: Path, slow: list[Route] | None = None
) -> BrowserContext:
    """The built site at its published address. Nothing reaches the real one.

    With `slow`, docs pages carry an image that never arrives, so `load` never fires.
    """

    def serve(route: Route) -> None:
        url = route.request.url.split("?")[0].split("#")[0]
        file = built_site / url.removeprefix(_SITE)
        file = file / "index.html" if file.is_dir() else file
        if slow is not None and url.endswith("/slow.png"):
            slow.append(route)
        elif not (url.startswith(_SITE) and file.is_file()):
            route.abort()
        elif slow is not None and url.endswith("/mcp/"):
            html = file.read_text(encoding="utf-8")
            route.fulfill(
                body=html.replace("</article>", '<img src="slow.png"></article>'),
                content_type="text/html",
            )
        else:
            route.fulfill(path=file)

    context = browser.new_context(viewport={"width": 1350, "height": 803})
    context.grant_permissions(["clipboard-read", "clipboard-write"], origin=_PUBLISHED)
    context.route(f"{_PUBLISHED}/**", serve)
    return context


def test_home_works_when_reached_before_the_docs_page_finished_loading(
    browser: Browser, built_site: Path
) -> None:
    held: list[Route] = []
    context = _published(browser, built_site, slow=held)
    try:
        page = context.new_page()
        with page.expect_response("**/sitemap.xml"):
            page.goto(f"{_SITE}mcp/", wait_until="domcontentloaded")
        assert page.evaluate("document.readyState") == "interactive"
        _follow(page, "a.md-header__brand", _SITE)
        assert _use_home(page)[0] == "speech"
    finally:
        context.close()


def test_losing_the_home_script_on_instant_arrival_leaves_the_site_usable(
    browser: Browser, built_site: Path
) -> None:
    context = _published(browser, built_site)
    try:
        page = context.new_page()
        page.route("**/javascripts/home.js", lambda route: route.abort())
        page.goto(f"{_SITE}mcp/", wait_until="networkidle")
        _follow(page, "a.md-header__brand", _SITE)
        for name in ("overview", "speech", "image", "video"):
            expect(page.locator(f"#nb-panel-{name}")).to_be_visible()
        _follow(page, '.nb-nav-actions a[href*="usage"]', f"{_SITE}usage/")
        expect(page.locator(".md-content h1")).to_be_visible()
    finally:
        context.close()


def test_home_works_after_instant_navigation(
    browser: Browser, built_site: Path
) -> None:
    context = _published(browser, built_site)
    try:
        direct = context.new_page()
        direct.goto(_SITE, wait_until="networkidle")
        layout = direct.evaluate(_LAYOUT)
        step = _use_home(direct)
        assert step[0] == "speech"
        # A visit that starts on home subscribes by another path: it must remount too.
        _follow(direct, '.nb-nav-actions a[href*="usage"]', f"{_SITE}usage/")
        _follow(direct, "a.md-header__brand", _SITE)
        assert _use_home(direct) == step

        page = context.new_page()
        page.goto(f"{_SITE}mcp/", wait_until="networkidle")
        _follow(page, "a.md-header__brand", _SITE)
        page.locator(".md-container .nb-js-ready").wait_for(timeout=5000)
        assert page.evaluate(_LAYOUT) == layout
        assert _use_home(page) == step

        _follow(page, '.nb-nav-actions a[href*="usage"]', f"{_SITE}usage/")
        _follow(page, "a.md-header__brand", _SITE)
        assert _use_home(page) == step
    finally:
        context.close()


_HEADER = """() => ({
  sheets: [...document.querySelectorAll('head link[rel=stylesheet]')]
    .map((link) => link.href.split('/').pop()),
  header: getComputedStyle(document.querySelector('.md-header')).backgroundColor,
  brand: getComputedStyle(document.querySelector('.md-header .nb-brand-name')).color,
})"""


_WATCH_EXTRA = """() => {
  window.nbExtraDetached = false;
  new MutationObserver((changes) => changes.forEach((change) => change.removedNodes.forEach((node) => {
    if (node.href?.endsWith('stylesheets/extra.css')) window.nbExtraDetached = true;
  }))).observe(document.head, { childList: true, subtree: true });
}"""

# A detached stylesheet stops applying until it loads again.
_EXTRA_STAYS = """() => !window.nbExtraDetached
  && !!document.head.querySelector(':scope > link[href$="stylesheets/extra.css"]')"""


def test_header_keeps_its_colours_while_analytics_has_not_answered(
    browser: Browser, built_site: Path
) -> None:
    """Instant navigation works before DOMContentLoaded, which waits for module scripts."""
    context = _published(browser, built_site)
    held: list[Route] = []
    try:
        direct = context.new_page()
        direct.goto(f"{_SITE}usage/", wait_until="networkidle")
        expected = direct.evaluate(_HEADER)
        page = context.new_page()
        page.route("**/beacon.min.js*", lambda route: held.append(route))
        # Instant navigation starts once the theme has read the sitemap. home.js never starts here.
        with page.expect_response("**/sitemap.xml"):
            page.goto(_SITE, wait_until="commit")
        page.wait_for_timeout(500)
        _follow(page, '.nb-nav-actions a[href*="usage"]', f"{_SITE}usage/")
        expect(page.locator(".md-content h1")).to_be_visible()
        assert held, "the analytics script was not requested"
        assert page.evaluate(_HEADER) == expected
    finally:
        context.close()


def test_header_keeps_its_colours_after_instant_navigation_from_home(
    browser: Browser, built_site: Path
) -> None:
    """A reordered stylesheet paints the header black and hides the black wordmark."""
    context = _published(browser, built_site)
    try:
        direct = context.new_page()
        direct.goto(f"{_SITE}usage/", wait_until="networkidle")
        expected = direct.evaluate(_HEADER)
        page = context.new_page()
        page.goto(_SITE, wait_until="networkidle")
        page.evaluate(_WATCH_EXTRA)
        for _ in range(2):
            _follow(page, '.nb-nav-actions a[href*="usage"]', f"{_SITE}usage/")
            expect(page.locator(".md-content h1")).to_be_visible()
            assert page.evaluate(_HEADER) == expected
            assert page.evaluate(_EXTRA_STAYS)
            _follow(page, "a.md-header__brand", _SITE)
            page.locator(".md-container .nb-js-ready").wait_for(timeout=5000)
            assert page.evaluate(_EXTRA_STAYS)
    finally:
        context.close()


def test_diagrams_fit_the_text_column_of_a_wide_window(
    browser: Browser, built_site: Path
) -> None:
    context = _published(browser, built_site)
    try:
        page = context.new_page()
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(f"{_SITE}architecture/", wait_until="networkidle")
        expect(page.locator("pre.diagram > svg")).to_have_count(5)
        assert (
            page.locator("pre.diagram").evaluate_all(
                "boxes => boxes.map((box) => box.scrollWidth - box.clientWidth)"
            )
            == [0] * 5
        )
    finally:
        context.close()


def test_diagrams_are_drawn_on_the_next_visit_after_a_lost_download(
    browser: Browser, built_site: Path
) -> None:
    context = _published(browser, built_site)
    try:
        page = context.new_page()
        page.route("**/mermaid.min.js", lambda route: route.abort())
        page.goto(f"{_SITE}architecture/", wait_until="networkidle")
        assert page.locator("pre.diagram > svg").count() == 0
        page.unroute("**/mermaid.min.js")
        _follow(page, "a.md-header__brand", _SITE)
        page.evaluate("history.back()")
        expect(page.locator("pre.diagram > svg")).to_have_count(5)
    finally:
        context.close()


@pytest.mark.parametrize("script", [True, False], ids=["home.js-lost", "no-scripts"])
def test_every_card_is_readable_without_the_home_script(
    browser: Browser, site_origin: str, script: bool
) -> None:
    context = browser.new_context(java_script_enabled=script)
    try:
        page = context.new_page()
        page.route("**/javascripts/home.js", lambda route: route.abort())
        page.goto(f"{site_origin}/", wait_until="load")
        for name in ("overview", "speech", "image", "video"):
            assert page.locator(f"#nb-panel-{name}").is_visible(), name
        assert not page.locator(".nb-deck-nav").is_visible()
        if script:
            assert page.locator("video[data-poster]:not([poster])").count() == 0
    finally:
        context.close()


_PHONE_AND_TABLET = (320, 360, 390, 480, 600, 640, 700, 720, 960, 1000, 1040, 1100)


@pytest.mark.parametrize("path", ["", "authentication/", "usage/"])
def test_no_page_scrolls_sideways_at_any_width(
    browser: Browser, site_origin: str, path: str
) -> None:
    page = browser.new_page(viewport={"width": 1280, "height": 700}, has_touch=True)
    try:
        wide = {}
        for width in _PHONE_AND_TABLET:
            page.set_viewport_size({"width": width, "height": 700})
            # A fresh load: a resize measures the header while it is still moving.
            page.goto(f"{site_origin}/{path}", wait_until="load")
            over = page.evaluate(
                "document.documentElement.scrollWidth"
                " - document.documentElement.clientWidth"
            )
            if over > 0:
                wide[width] = over
        assert wide == {}
    finally:
        page.close()


def test_the_smallest_header_keeps_the_controls_beside_the_name(
    browser: Browser, site_origin: str
) -> None:
    page = browser.new_page(viewport={"width": 320, "height": 640}, has_touch=True)
    try:
        page.goto(f"{site_origin}/authentication/", wait_until="load")
        brand = page.locator(".md-header .nb-brand").bounding_box()
        assert brand is not None
        for control in ('label[for="__search"]', 'label[for^="__palette"]:visible'):
            box = page.locator(
                f".md-header__inner > {control}, .md-header__option {control}"
            ).first.bounding_box()
            assert box is not None, control
            assert (
                abs(box["y"] + box["height"] / 2 - brand["y"] - brand["height"] / 2)
                < 12
            ), control
    finally:
        page.close()


# Playwright's Chromium has no H.264, so playback state is faked; events stay async.
_FAKE_MEDIA_PLAYBACK = """
const playing = new WeakSet();
Object.defineProperty(HTMLMediaElement.prototype, "paused", {
  configurable: true,
  get() { return !playing.has(this); },
});
HTMLMediaElement.prototype.play = function () {
  if (!playing.has(this)) {
    playing.add(this);
    setTimeout(() => this.dispatchEvent(new Event("play")));
  }
  return Promise.resolve();
};
HTMLMediaElement.prototype.pause = function () {
  if (playing.delete(this)) setTimeout(() => this.dispatchEvent(new Event("pause")));
};
"""


@contextmanager
def _page(
    browser: Browser, url: str, *, init_script: str = "", motion: str = "reduce"
) -> Iterator[Page]:
    context = browser.new_context(
        viewport={"width": 1280, "height": 900},
        reduced_motion="reduce" if motion == "reduce" else "no-preference",
    )
    try:
        page = context.new_page()
        if init_script:
            page.add_init_script(init_script)
        page.goto(url, wait_until="networkidle")
        yield page
    finally:
        context.close()


def test_a_stale_play_rejection_does_not_stop_the_next_sample(
    browser: Browser, site_origin: str
) -> None:
    stub = """
    window.__rejects = [];
    HTMLMediaElement.prototype.play = function () {
      return new Promise((_resolve, reject) => window.__rejects.push(reject));
    };
    """
    with _page(browser, f"{site_origin}/voices/", init_script=stub) as page:
        buttons = page.locator(".nb-play")
        buttons.nth(0).click()
        buttons.nth(1).click()
        page.evaluate("window.__rejects[0](new Error('aborted'))")
        assert buttons.nth(1).get_attribute("aria-pressed") == "true"

        # The current sample's own failure still resets its button.
        page.evaluate("window.__rejects[1](new Error('unsupported'))")
        expect(buttons.nth(1)).to_have_attribute("aria-pressed", "false")


def test_a_clip_the_visitor_paused_stays_paused(
    browser: Browser, site_origin: str
) -> None:
    with _page(
        browser, f"{site_origin}/", init_script=_FAKE_MEDIA_PLAYBACK, motion="full"
    ) as page:
        clip = "document.querySelector('[data-video-clip=\"16:9\"]')"

        def switch_away_and_back() -> None:
            page.locator("#nb-tab-speech").click()
            page.wait_for_function(f"{clip}.paused")
            page.locator("#nb-tab-video").click()
            page.wait_for_timeout(300)

        page.locator("#nb-tab-video").click()
        page.wait_for_function(f"!{clip}.paused")

        # A pause made by the page itself does not count as the visitor's.
        switch_away_and_back()
        assert page.evaluate(f"!{clip}.paused")

        page.evaluate(f"{clip}.pause()")
        page.wait_for_timeout(100)
        page.locator("#nb-tab-speech").click()
        page.locator("#nb-tab-video").click()
        page.wait_for_timeout(300)
        assert page.evaluate(f"{clip}.paused"), "the visitor's pause was overridden"

        page.evaluate(f"{clip}.play()")
        page.wait_for_timeout(100)
        switch_away_and_back()
        assert page.evaluate(f"!{clip}.paused")


def test_selecting_command_text_does_not_flip_the_card(
    browser: Browser, site_origin: str
) -> None:
    with _page(browser, f"{site_origin}/") as page:
        tab = page.locator("#nb-tab-speech")
        tab.click()
        code = page.locator('[data-nb-cmd-output="speech"]')
        code.scroll_into_view_if_needed()
        box = code.bounding_box()
        assert box
        y = box["y"] + box["height"] / 2
        page.mouse.move(box["x"] + box["width"] - 5, y)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] - 200, y, steps=10)
        page.mouse.up()
        expect(tab).to_have_attribute("aria-selected", "true")


def test_toggle_buttons_report_the_selected_state(
    browser: Browser, site_origin: str
) -> None:
    groups = (
        "data-nb-example-idx",
        "data-speech-voice-mode",
        "data-speech-source",
        "data-nb-shell",
        "data-image-mode",
        "data-image-aspect",
        "data-video-mode",
        "data-video-aspect",
        "data-nb-history-tab",
    )
    mismatches = """(attr) => [...document.querySelectorAll(`button[${attr}]`)]
        .filter((b) => b.getAttribute("aria-pressed")
            !== String(b.classList.contains("is-selected")))
        .map((b) => b.outerHTML.slice(0, 120))"""
    clicks = (
        ("overview", '[data-nb-example-idx="1"]'),
        ("speech", '[data-speech-voice-mode="dialogue"]'),
        ("speech", '[data-speech-source="file"]'),
        ("image", '[data-image-mode="image.i2i"]'),
        ("image", '[data-image-aspect="9:16"]'),
        ("image", '[data-nb-shell="pwsh"] >> visible=true'),
        ("video", '[data-video-mode="video.r2v"]'),
        ("video", '[data-video-aspect="9:16"]'),
    )
    with _page(browser, f"{site_origin}/") as page:
        for attr in groups:
            assert page.evaluate(mismatches, attr) == [], f"before any click: {attr}"
        for card, selector in clicks:
            page.locator(f"#nb-tab-{card}").click()
            page.locator(selector).click()
            expect(page.locator(selector)).to_have_attribute("aria-pressed", "true")
        for attr in groups:
            assert page.evaluate(mismatches, attr) == [], f"after clicks: {attr}"


def test_removing_a_reference_keeps_keyboard_focus_in_the_list(
    browser: Browser, site_origin: str
) -> None:
    with _page(browser, f"{site_origin}/") as page:
        page.locator("#nb-tab-image").click()
        page.locator('[data-image-mode="image.i2i"]').click()
        add = page.locator("[data-image-add-ref]")
        add.click()
        add.click()
        remove = page.locator("[data-image-refs-list] .nb-ref-remove")
        while remove.count():
            remove.last.focus()
            page.keyboard.press("Enter")
            focused = page.evaluate(
                "!!document.activeElement.closest('[data-image-refs-list]')"
            )
            assert focused, "focus left the reference list"


@pytest.mark.parametrize("key", ["Enter", "Space"])
def test_home_header_search_opens_from_the_keyboard(
    browser: Browser, site_origin: str, key: str
) -> None:
    with _page(browser, f"{site_origin}/") as page:
        search = page.locator(".nb-topbar [data-nb-search]")
        for _ in range(8):
            page.keyboard.press("Tab")
            if search.evaluate("el => el === document.activeElement"):
                break
        expect(search).to_be_focused()
        expect(search).to_have_accessible_name("Search documentation")
        page.keyboard.press(key)
        expect(page.locator(".md-search__input")).to_be_focused()
        assert page.locator("#__search").is_checked()


@pytest.mark.parametrize("path", ["/", "/404.html"])
def test_page_body_gives_no_element_a_role_it_may_not_take(
    browser: Browser, site_origin: str, path: str
) -> None:
    with _page(browser, f"{site_origin}{path}") as page:
        # A label or an article may not take these roles; assistive tools reject the tree.
        expect(page.locator("label[role], article[role]")).to_have_count(0)


def _domain_refuses(check: Callable[[], object]) -> bool:
    try:
        check()
    except MuseProblem:
        return True
    return False


@pytest.mark.parametrize(
    ("card", "suffix"), [("speech", ".mp3"), ("image", ".webp"), ("video", ".mp4")]
)
def test_builder_refuses_the_output_names_the_cli_refuses(
    browser: Browser, site_origin: str, tmp_path: Path, card: str, suffix: str
) -> None:
    other = ".mp3" if suffix != ".mp3" else ".webp"
    names = [
        f"clip{suffix}",
        f"CLIP{suffix.upper()}",
        "clip",
        suffix,
        f"v1.2{suffix}",
        "v1.2/clip",
        f"clip{other}",
        "clip.png",
        "clip.txt",
    ]
    with _page(browser, f"{site_origin}/") as page:
        page.locator(f"#nb-tab-{card}").click()
        warn = page.locator(f'[data-nb-cmd-warn="{card}"]')
        for mode in ("file", "dir"):
            page.locator(f'input[value="{mode}"][data-{card}-out-mode]').check(
                force=True
            )
            for name in names:
                path = tmp_path / mode / name
                output = FileOutput(
                    path if mode == "file" else None,
                    path if mode == "dir" else None,
                    "stem",
                    suffix,
                )
                refused = _domain_refuses(output.check)
                page.locator(f"[data-{card}-out-val]").fill(name)
                assert warn.is_visible() == refused, f"{mode} {name!r}"

        # Python 3.14 reads a trailing dot as a suffix, so the CLI refuses it there.
        page.locator(f'input[value="file"][data-{card}-out-mode]').check(force=True)
        page.locator(f"[data-{card}-out-val]").fill("clip.")
        assert warn.is_visible()


@pytest.mark.parametrize(
    ("card", "kind"), [("image", MediaKind.IMAGE), ("video", MediaKind.VIDEO)]
)
def test_builder_refuses_the_prompts_the_cli_refuses(
    browser: Browser, site_origin: str, card: str, kind: MediaKind
) -> None:
    prompts = (
        "A stone bridge at dawn",
        "A bridge like [this one](https://example.com)",
        "Fish &amp; chips on a plate",
        "A sign reading &#163; five",
        "Salt & pepper; a still life",
        "A [bracketed] word (and another)",
        "Three **bold** boats at 5%",
    )
    with _page(browser, f"{site_origin}/") as page:
        page.locator(f"#nb-tab-{card}").click()
        warn = page.locator(f'[data-nb-cmd-warn="{card}"]')
        copy = page.locator(f'[data-nb-copy-card="{card}"]')
        for prompt in prompts:
            refused = _domain_refuses(
                lambda p=prompt: MediaRequest(kind=kind, prompt=p, mode="text")
            )
            page.locator(f"[data-{card}-prompt]").fill(prompt)
            assert warn.is_visible() == refused, prompt
            assert copy.is_disabled() == refused, prompt


_SEARCH_SETTLED = """() => document.querySelector('#__search').checked && document.getAnimations()
  .every((a) => a.timeline !== document.timeline || a.playState !== 'running')"""


@pytest.mark.parametrize("width", [960, 1100, 1280, 1600])
def test_open_search_keeps_the_header_inside_the_window(
    browser: Browser, site_origin: str, width: int
) -> None:
    page = browser.new_page(viewport={"width": width, "height": 700})
    try:
        page.goto(f"{site_origin}/usage/")
        page.locator(".md-search__input").click()
        page.wait_for_function(_SEARCH_SETTLED)
        repo = page.locator(".md-header__source").bounding_box()
        search = page.locator(".md-search__inner").bounding_box()
        results = page.locator(".md-search__scrollwrap").bounding_box()
        assert repo
        assert search
        assert results
        assert repo["x"] + repo["width"] <= width
        assert results["width"] <= search["width"]
    finally:
        page.close()


def test_open_search_on_a_phone_does_not_cover_the_result_count(
    browser: Browser, site_origin: str
) -> None:
    page = browser.new_page(viewport={"width": 390, "height": 700})
    try:
        page.goto(f"{site_origin}/usage/")
        page.locator("label[for=__search].md-header__button").click()
        page.locator(".md-search__input").press_sequentially("voice")
        page.locator(".md-search-result__meta", has_text="matching").wait_for()
        page.wait_for_function(_SEARCH_SETTLED)
        field = page.locator(".md-search__input").bounding_box()
        count = page.locator(".md-search-result__meta").bounding_box()
        assert field
        assert count
        assert field["y"] + field["height"] <= count["y"]
    finally:
        page.close()
