"""Each module of the browser package imports only the modules below it."""

from __future__ import annotations

import re
from pathlib import Path

from musectl.adapters.browser import gateway

MAY_IMPORT = {
    "__init__": set[str](),
    "selectors": set[str](),
    "navigation": {"selectors"},
    "settings": {"navigation", "selectors"},
    "turn": {"navigation", "selectors"},
    "gateway": {"settings", "turn"},
}


def test_the_browser_modules_import_in_one_direction() -> None:
    found = {
        path.stem: set(
            re.findall(
                r"musectl\.adapters\.browser\.(\w+)", path.read_text(encoding="utf-8")
            )
        )
        for path in Path(gateway.__file__).parent.glob("*.py")
    }
    assert found.keys() == MAY_IMPORT.keys()
    assert found["gateway"] == MAY_IMPORT["gateway"]
    for name, imported in found.items():
        assert imported <= MAY_IMPORT[name], name
