"""Every name that a source file imports, for the tests that guard the architecture."""

from __future__ import annotations

import ast
from pathlib import Path

SOURCE = Path(__file__).parents[1] / "src"


def package_of(path: Path) -> str:
    """The package that holds the file at ``path``: ``musectl.cli`` for a command."""
    return ".".join(path.relative_to(SOURCE).parent.parts)


def imported_names(path: Path, source: str) -> list[tuple[int, str]]:
    """The line and full name of each import, relative imports resolved."""
    package = package_of(path)
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package.rsplit(".", node.level - 1)[0]
                base = f"{parent}.{base}" if base else parent
            found += [(node.lineno, f"{base}.{alias.name}") for alias in node.names]
    return found
