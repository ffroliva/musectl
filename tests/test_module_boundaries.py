"""A module shows its public names in ``__init__``; its ``_`` files stay private."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.imported_names import SOURCE, imported_names, package_of


def _private_file(name: str) -> str | None:
    """The package whose private file ``name`` reaches, or ``None``."""
    parts = name.split(".")
    for end, part in enumerate(parts):
        file = SOURCE.joinpath(*parts[:end], f"{part}.py")
        if part.startswith("_") and not part.startswith("__") and file.is_file():
            return ".".join(parts[:end])
    return None


def private_imports(path: Path, source: str) -> list[str]:
    """The private files of other packages that ``source``, stored at ``path``, imports."""
    return [
        name
        for _, name in imported_names(path, source)
        if _private_file(name) not in (None, package_of(path))
    ]


def test_no_package_imports_the_private_files_of_another() -> None:
    found = {
        str(path.relative_to(SOURCE)): private
        for path in SOURCE.rglob("*.py")
        if (private := private_imports(path, path.read_text(encoding="utf-8")))
    }
    assert found == {}


@pytest.mark.parametrize("outside", ["configurator.py", "cli/x.py"])
@pytest.mark.parametrize(
    "line",
    [
        "from musectl.updates._uv import UvInstallation",
        "from musectl.updates import _uv",
        "import musectl.updates._uv",
    ],
)
def test_the_check_sees_each_way_to_import_a_private_file(
    outside: str, line: str
) -> None:
    assert private_imports(SOURCE / "musectl" / outside, line)
    assert not private_imports(SOURCE / "musectl" / "updates" / "x.py", line)


def test_the_check_sees_relative_imports_and_allows_public_names() -> None:
    command = SOURCE / "musectl" / "cli" / "x.py"
    assert private_imports(command, "from ..updates._uv import UvInstallation")
    assert private_imports(command, "from ..updates import _uv")
    assert not private_imports(command, "from ..updates import update")
