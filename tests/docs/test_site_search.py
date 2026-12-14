"""The home page's search panel must open by the search button."""

from __future__ import annotations

import re
from pathlib import Path

CSS = Path(__file__).resolve().parents[2] / "docs" / "stylesheets" / "home.css"


def test_home_search_panel_opens_at_the_button_side() -> None:
    css = re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.DOTALL)
    rules = re.findall(r"([^{}]+)\{([^{}]*)\}", css)
    header = " ".join(
        body
        for name, body in rules
        if name.split(",")[-1].strip() == "body:has(.nb-home) .md-header__inner"
    )
    assert "justify-content: flex-end" in header
    assert "max-width: 1360px" in header  # the width of the card the button sits in
