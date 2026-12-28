"""A module shows its public names in ``__init__``; its ``_`` files stay private."""

from __future__ import annotations

import ast
from pathlib import Path

SOURCE = Path(__file__).parents[1] / "src"


def private_imports(path: Path, source: str) -> list[str]:
    """The private files of other packages that ``source``, stored at ``path``, imports."""
    own = ".".join(path.parent.parts) + "."
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module:
            names += [f"{node.module}.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
    return [
        name
        for name in names
        if name.startswith("musectl.")
        and not name.startswith(own)
        # The last part may be a private name in a public file, which is not a file.
        and any(
            (SOURCE.joinpath(*name.split(".")[:end])).with_suffix(".py").is_file()
            and part.startswith("_")
            for end, part in enumerate(name.split("."), start=1)
        )
    ]


def test_no_package_imports_the_private_files_of_another() -> None:
    found = {
        str(path.relative_to(SOURCE)): private
        for path in SOURCE.rglob("*.py")
        if (
            private := private_imports(
                path.relative_to(SOURCE), path.read_text(encoding="utf-8")
            )
        )
    }
    assert found == {}


def test_the_check_sees_each_way_to_import_a_private_file() -> None:
    outside, inside = Path("musectl/cli/x.py"), Path("musectl/updates/x.py")
    for line in (
        "from musectl.updates._uv import UvInstallation",
        "from musectl.updates import _uv",
        "import musectl.updates._uv",
    ):
        assert private_imports(outside, line), line
        assert not private_imports(inside, line), line
    assert not private_imports(outside, "from musectl.updates import update")
