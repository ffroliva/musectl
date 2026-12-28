"""Where the samples are kept."""

from __future__ import annotations

from importlib import resources
from pathlib import Path


def read_sample(file: str) -> bytes:
    """From ``musectl/_samples`` (put there by ``hatch_build.py``), else ``docs/assets``."""
    packaged = resources.files("musectl") / "_samples"
    if packaged.is_dir():
        return packaged.joinpath(file).read_bytes()
    return (Path(__file__).parents[3] / "docs" / "assets" / file).read_bytes()
