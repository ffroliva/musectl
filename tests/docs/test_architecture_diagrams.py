"""The diagrams of docs/ARCHITECTURE.md: true to the imports."""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
PACKAGE = ROOT / "src" / "musectl"
PAGE = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
DIAGRAMS = re.findall(r"^```mermaid\n(.*?)^```", PAGE, re.MULTILINE | re.DOTALL)


def _imports_between_layers() -> set[tuple[str, str]]:
    found = set()
    for path in PACKAGE.rglob("*.py"):
        layer = path.relative_to(PACKAGE).with_suffix("").parts[0]
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            root, _, rest = node.module.partition(".")
            if root == "musectl":
                names = [rest.split(".")[0]] if rest else [a.name for a in node.names]
                found |= {(layer, name) for name in names if name != layer}
    return {(a, b) for a, b in found if a != "__init__" and not b.startswith("__")}


def test_the_package_diagram_shows_exactly_the_imports_between_layers() -> None:
    packages = PAGE.partition("### Packages")[2]
    diagram = re.search(r"```mermaid\n(.*?)```", packages, re.DOTALL)
    assert diagram, "no package diagram"
    arrows = set(re.findall(r"^\s*(\w+) --> (\w+)$", diagram[1], re.MULTILINE))
    assert arrows == _imports_between_layers()


def test_every_diagram_has_a_title_and_a_description() -> None:
    assert len(DIAGRAMS) == 5
    for diagram in DIAGRAMS:
        assert "accTitle: " in diagram
        assert "accDescr: " in diagram
