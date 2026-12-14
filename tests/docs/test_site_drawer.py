"""The menu drawer on a narrow screen must not bounce."""

from __future__ import annotations

import re
from pathlib import Path

CSS = Path(__file__).resolve().parents[2] / "docs" / "stylesheets" / "extra.css"


def _declarations(selector: str) -> str:
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.DOTALL)
    blocks = re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    return " ".join(body for name, body in blocks if name.strip() == selector)


def test_drawer_does_not_snap_back() -> None:
    body = _declarations(".md-sidebar--primary .md-nav__list")
    assert "scroll-snap-type: none" in body


def test_drawer_end_does_not_scroll_the_page_behind() -> None:
    body = _declarations(".md-nav--primary > .md-nav__list")
    assert "overscroll-behavior: contain" in body
