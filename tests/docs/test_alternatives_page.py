"""Checks for docs/ALTERNATIVES.md: scope, sources, pricing, neutrality and registration."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PAGE = DOCS / "ALTERNATIVES.md"


def test_alternatives_page_covers_all_tools_with_dated_primary_sources() -> None:
    assert PAGE.is_file(), "docs/ALTERNATIVES.md is missing"
    text = PAGE.read_text(encoding="utf-8")
    assert text.isascii(), "docs/ALTERNATIVES.md must be ASCII"

    # Exactly one Markdown comparison table.
    table_blocks = re.findall(r"(?:^\|.*$\n?)+", text, flags=re.MULTILINE)
    assert len(table_blocks) == 1, f"expected 1 table, found {len(table_blocks)}"
    table = table_blocks[0]

    for url in (
        "https://github.com/nikships/muse-cli",
        "https://github.com/czg86389-hub/muse2api",
        "https://github.com/andrew-babo/muse4ai",
        "https://dev.meta.ai/docs/pricing-rate-limits",
    ):
        assert url in text, f"missing source URL {url}"

    for tool in ("musectl", "muse-cli", "muse2api", "muse4ai", "Meta Model API"):
        assert tool in table, f"missing {tool!r} in comparison table"

    assert "2026-12-28" in text
    assert "$0.01" in text
    assert "$0.08" in text
    assert "not documented" in table.lower()
    assert "## When another tool fits better" in text

    # Avoid subjective claims about musectl.
    for forbidden in ("reliable", "robust", "secure", "best"):
        assert not re.search(rf"\b{forbidden}\b", text, re.IGNORECASE), (
            f"forbidden word {forbidden!r} found in docs/ALTERNATIVES.md"
        )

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
