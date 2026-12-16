"""The configurator is the only module outside ``adapters`` that imports an adapter."""

from __future__ import annotations

import ast
from pathlib import Path

import musectl

PACKAGE = Path(musectl.__file__).parent


def _imports_adapters(path: Path) -> list[int]:
    """Lines of ``path`` that import ``musectl.adapters``, relative imports included."""
    module = ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts)
    package = module.rsplit(".", 1)[0] if path.name != "__init__.py" else module
    lines = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package.rsplit(".", node.level - 1)[0]
                base = f"{parent}.{base}" if base else parent
            names = [base, *(f"{base}.{alias.name}" for alias in node.names)]
        else:
            continue
        if any(
            n == "musectl.adapters" or n.startswith("musectl.adapters.") for n in names
        ):
            lines.append(node.lineno)
    return lines


def test_only_the_configurator_imports_adapters():
    outside = [
        path
        for path in PACKAGE.rglob("*.py")
        if path.relative_to(PACKAGE).parts[0] != "adapters"
        and path.name != "configurator.py"
    ]
    found = {
        str(path.relative_to(PACKAGE)): lines
        for path in outside
        if (lines := _imports_adapters(path))
    }

    assert outside
    assert found == {}


def test_the_guard_sees_absolute_relative_and_type_only_imports(tmp_path, monkeypatch):
    sample = PACKAGE / "cli" / "sample.py"
    cases = {
        "import musectl.adapters.output\n": [1],
        "from musectl.adapters import config_store\n": [1],
        "from ..adapters.output import FileOutput\n": [1],
        "from .. import adapters\n": [1],
        "if TYPE_CHECKING:\n    from musectl.adapters.lock import FileLock\n": [2],
        "from musectl.application import ports\nfrom . import advice\n": [],
    }
    for source, expected in cases.items():
        monkeypatch.setattr(Path, "read_text", lambda self, encoding=None, s=source: s)
        assert _imports_adapters(sample) == expected, source
