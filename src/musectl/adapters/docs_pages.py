"""The documentation pages: inside an installed wheel, or a checkout's ``docs/``."""

from __future__ import annotations

from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path


def pages_dir() -> Traversable:
    """``musectl/_docs`` (put there by ``hatch_build.py``), else ``docs/``."""
    packaged = resources.files("musectl") / "_docs"
    if packaged.is_dir():
        return packaged
    return Path(__file__).parents[3] / "docs"


def read_pages() -> dict[str, str]:
    """Each page's text by its path under ``docs/``: top level, then reference."""
    directory = pages_dir()
    if not directory.is_dir():
        return {}
    pages = _markdown(directory, "")
    reference = directory / "reference"
    if reference.is_dir():
        pages |= _markdown(reference, "reference/")
    return pages


def _markdown(directory: Traversable, prefix: str) -> dict[str, str]:
    found = (p for p in directory.iterdir() if p.name.endswith(".md") and p.is_file())
    return {
        prefix + page.name: page.read_text(encoding="utf-8")
        for page in sorted(found, key=lambda p: p.name.lower().replace("_", "-"))
    }
