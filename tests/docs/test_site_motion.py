"""Scroll entrances on the home page: every piece the script animates must exist."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS = (ROOT / "docs" / "javascripts" / "home.js").read_text(encoding="utf-8")
CSS = (ROOT / "docs" / "stylesheets" / "home.css").read_text(encoding="utf-8")
PAGE = (ROOT / "website" / "overrides" / "main.html").read_text(encoding="utf-8")


def test_every_animated_piece_is_on_the_page() -> None:
    match = re.search(r'const ENTRANCE_PIECES =\s*"([^"]+)";', JS)
    assert match, "home.js lists the pieces it animates"
    classes = set(re.findall(r"\.(nb-[\w-]+)", match[1]))
    assert len(classes) >= 6
    page_classes = set(" ".join(re.findall(r'class="([^"]+)"', PAGE)).split())
    assert classes - page_classes == set()


def test_entrances_are_styled_and_leave_nothing_behind() -> None:
    assert ".nb-wait" in CSS
    rule = re.search(r"\.nb-enter \{([^}]*)\}", CSS)
    assert rule and "backwards" in rule[1]  # no transform stays after the entrance
    assert "animation-timeline: scroll(" in CSS
