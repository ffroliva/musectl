"""The capability summary, positioning and historical-page reconciliation.

The summary is generated from the release artifacts; these tests hold the
committed outputs, the public surfaces and the manifests to the same facts,
so an AI answer or a directory listing can quote any of them safely.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
_spec = importlib.util.spec_from_file_location(
    "capability_summary", ROOT / "scripts" / "release" / "capability_summary.py"
)
assert _spec is not None
assert _spec.loader is not None
capability = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(capability)

SUMMARY = capability.build_summary()
STABLE = SUMMARY["stable_release"]["version"]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_the_committed_summary_matches_the_release_artifacts() -> None:
    assert capability.main(["--check"]) == 0
    published = json.loads(_read("docs/capabilities.json"))
    assert published == SUMMARY
    assert published["identity"]["pypi_identifier"] == "musectl"
    assert published["identity"]["mcp_registry_name"] == "io.github.ffroliva/musectl"
    assert published["identity"]["official"] is False
    assert published["mcp"]["default_tool_count"] == 12
    assert published["mcp"]["generation_default"] == "off"
    assert published["development"]["manifest_versions"] == {
        name: SUMMARY["development"]["version"]
        for name in SUMMARY["development"]["manifest_versions"]
    }


def test_stable_and_development_versions_are_not_confused() -> None:
    page = _read("docs/CAPABILITIES.md")
    assert f"Current stable release | {STABLE}" in page
    assert SUMMARY["development"]["version"] in page
    if SUMMARY["development"]["version"] != STABLE:
        assert "not the version PyPI installs by default" in page
    # The verification fields keep the failures and the gaps, not just passes.
    live = SUMMARY["verification"]["stable_live_run"]
    assert live["passed"] in page
    assert live["failed"] in page
    assert SUMMARY["verification"]["not_verified"]
    for item in SUMMARY["verification"]["not_verified"]:
        assert item in page


@pytest.mark.parametrize(
    "relative",
    [
        "README.md",
        "docs/INDEX.md",
        "docs/MCP.md",
        "docs/CLAUDE_CODE.md",
        "docs/CODEX.md",
        "docs/CAPABILITIES.md",
        "docs/GEO_EVALUATION.md",
        "llms.txt",
        "docs/llms.txt",
    ],
)
def test_every_lead_surface_states_the_positioning(relative: str) -> None:
    text = " ".join(_read(relative).split())
    for phrase in (
        "open-source local",
        "external agents",
        "consumer Muse account",
        "not an official Meta API",
        "does not add MCP tools into Muse",
    ):
        assert phrase in text, f"{relative} lacks {phrase!r}"


@pytest.mark.parametrize("relative", ["README.pt-BR.md", "README.zh-CN.md"])
def test_translations_keep_the_positioning_and_stable_version(
    relative: str,
) -> None:
    text = _read(relative)
    assert "Claude Code" in text
    assert "Codex" in text
    assert f"releases/tag/v{STABLE}" in text


def test_historical_records_name_their_version_and_the_current_stable() -> None:
    records = sorted(DOCS.glob("LIVE_VERIFICATION_v*.md"))
    assert records
    for record in records:
        text = record.read_text(encoding="utf-8")
        version = record.stem.removeprefix("LIVE_VERIFICATION_v")
        assert version in text.splitlines()[0] or version in text[:400]
        assert "LIVE_VERIFICATION.md" in text, record.name
        assert "CAPABILITIES.md" in text, record.name
        assert f"releases/tag/v{STABLE}" in text or version == STABLE, record.name
    first_run = _read("docs/FIRST_RUN.md")
    assert "Historical record" in first_run
    assert f"releases/tag/v{STABLE}" in first_run


def test_both_llms_files_name_the_stable_release_and_guides() -> None:
    for relative in ("llms.txt", "docs/llms.txt"):
        text = _read(relative)
        assert f"Current stable release: {STABLE}" in text, relative
        assert "io.github.ffroliva/musectl" in text, relative
        assert "capabilities.json" in text, relative
        assert "claude-code/" in text, relative
        assert "codex/" in text, relative
        assert "live-verification-v0.2.0" not in text or STABLE in text


def test_manifest_descriptions_state_the_defaults() -> None:
    server = json.loads(_read("server.json"))
    # The MCP Registry schema caps the description at 100 characters.
    assert len(server["description"]) <= 100
    for relative in (
        "server.json",
        "mcpb/manifest.json",
        ".codex-plugin/plugin.json",
        "plugins/musectl/.claude-plugin/plugin.json",
        ".claude-plugin/marketplace.json",
    ):
        description = json.loads(_read(relative))["description"].lower()
        assert "unofficial" in description, relative
        assert "local" in description, relative
    bundle = json.loads(_read("mcpb/manifest.json"))
    assert bundle["user_config"]["acknowledgeSpending"]["default"] is False
    smithery = _read("smithery.yaml")
    assert "acknowledgeSpending" in smithery
    assert "default: false" in smithery
    glama = json.loads(_read("glama.json"))
    assert "MUSECTL_MCP_SPEND" not in json.dumps(glama)


def test_the_glama_example_in_the_docs_is_read_only() -> None:
    for relative in ("README.md", "docs/MCP.md", "docs/CAPABILITIES.md"):
        text = _read(relative)
        assert "musectl_get_credits" in text, relative
        assert "read-only example" in text.lower(), relative


def test_client_guides_start_read_only_and_name_the_opt_in() -> None:
    for relative, setup in (
        ("docs/CLAUDE_CODE.md", "claude mcp add musectl"),
        ("docs/CODEX.md", "musectl mcp setup --target codex"),
    ):
        text = _read(relative)
        assert text.index(setup) < text.index("MUSECTL_MCP_SPEND"), relative
        assert "--no-content-reads" in text, relative
        assert "unverified" in text, relative
        assert "musectl_get_credits" in text, relative


def test_the_live_validation_plan_claims_nothing_ran() -> None:
    text = _read("docs/LIVE_VALIDATION_PLAN.md")
    for phrase in (
        "not a result",
        "Fresh, user-led sign-in",
        "Quota before and after",
        "Never re-send after ambiguity",
        "playable MP4",
        "macOS and Linux",
    ):
        assert phrase in text
    assert not re.search(r"\bpassed\b.*\b2026-", text)


def test_the_homepage_names_the_stable_version() -> None:
    home = _read("website/overrides/main.html")
    assert f'"softwareVersion": "{STABLE}"' in home
    assert "stable release is" in home
    assert STABLE in home
    assert "does not add MCP tools into Muse" in home
