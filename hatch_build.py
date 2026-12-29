"""Ship ``docs/*.md`` and ``docs/reference/*.md`` for ``musectl docs``; other folders stay out.

A hook rather than ``force-include = {"docs" = ...}``: hatchling's exclude
patterns do not apply to forced inclusions, so other subfolders would ship too.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface  # type: ignore

# What `musectl demo` saves; tests/test_build.py keeps this equal to musectl.demo.
SAMPLES = (
    "voices/harbour-lights.mp3",
    "examples/bridge.webp",
    "clips/paper-lantern.mp4",
)


class DocsBuildHook(BuildHookInterface):  # type: ignore[type-arg]
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        # An editable install reads the checkout's own docs/.
        if version == "editable":
            return
        docs = Path(self.root, "docs")
        pages = sorted(docs.glob("*.md"))
        if not pages:
            raise ValueError("no docs/*.md pages: refusing to build an empty manual")
        for page in pages:
            build_data["force_include"][str(page)] = f"musectl/_docs/{page.name}"
        for page in sorted((docs / "reference").glob("*.md")):
            build_data["force_include"][str(page)] = (
                f"musectl/_docs/reference/{page.name}"
            )
        for file in SAMPLES:
            build_data["force_include"][str(docs / "assets" / file)] = (
                f"musectl/_samples/{file}"
            )
