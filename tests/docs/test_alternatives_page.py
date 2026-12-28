"""Checks for docs/ALTERNATIVES.md: its sources and its registration."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PAGE = DOCS / "ALTERNATIVES.md"


def test_alternatives_page_names_its_sources_and_is_registered() -> None:
    assert PAGE.is_file(), "docs/ALTERNATIVES.md is missing"
    text = PAGE.read_text(encoding="utf-8")
    for url in (
        "https://github.com/nikships/muse-cli",
        "https://github.com/czg86389-hub/muse2api",
        "https://github.com/andrew-babo/muse4ai",
        "https://dev.meta.ai/docs/pricing-rate-limits",
    ):
        assert url in text, f"missing source URL {url}"

    # Registered across the documentation entry points.
    assert "(ALTERNATIVES.md)" in (DOCS / "INDEX.md").read_text(encoding="utf-8")
    assert "ALTERNATIVES.md" in (ROOT / "website" / "mkdocs.yml").read_text(
        encoding="utf-8"
    )
    assert '"ALTERNATIVES.md"' in (ROOT / "website" / "hooks.py").read_text(
        encoding="utf-8"
    )
    assert "docs/ALTERNATIVES.md" in (ROOT / "llms.txt").read_text(encoding="utf-8")
    assert "alternatives/" in (DOCS / "llms.txt").read_text(encoding="utf-8")
