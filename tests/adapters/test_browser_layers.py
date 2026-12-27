"""Each module of the browser package imports only the modules below it."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from musectl.adapters.browser import gateway

PACKAGE = "musectl.adapters.browser"
MAY_IMPORT = {
    "__init__": set[str](),
    "selectors": set[str](),
    "navigation": {"selectors"},
    "settings": {"navigation", "selectors"},
    "turn": {"navigation", "selectors"},
    "gateway": {"settings", "turn"},
}


def _imports(source: str) -> set[str]:
    """The modules of the package that ``source`` imports, in any form."""
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = PACKAGE.rsplit(".", node.level - 1)[0]
                base = f"{parent}.{base}" if base else parent
            names += [base, *(f"{base}.{alias.name}" for alias in node.names)]
    inside = (n.removeprefix(f"{PACKAGE}.") for n in names if n.startswith(PACKAGE))
    return {name.split(".")[0] for name in inside} & MAY_IMPORT.keys()


def test_the_browser_modules_import_in_one_direction() -> None:
    found = {
        path.stem: _imports(path.read_text(encoding="utf-8"))
        for path in Path(gateway.__file__).parent.glob("*.py")
    }
    assert found.keys() == MAY_IMPORT.keys()
    assert found["gateway"] == MAY_IMPORT["gateway"]
    for name, imported in found.items():
        assert imported <= MAY_IMPORT[name], name


@pytest.mark.parametrize(
    "line",
    [
        "import musectl.adapters.browser.turn",
        "from musectl.adapters.browser import turn",
        "from musectl.adapters.browser.turn import Turns",
        "from musectl.adapters import browser; from .turn import Turns",
        "from . import turn",
        "from ..browser.turn import Turns",
    ],
)
def test_every_form_of_import_is_seen(line: str) -> None:
    assert _imports(line) == {"turn"}
