"""``docs/okf`` is an Open Knowledge Format v0.3 bundle.

https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

BUNDLE = Path(__file__).resolve().parents[2] / "docs" / "okf"
CONCEPTS = sorted(p for p in BUNDLE.glob("**/*.md") if p.name != "index.md")


def _read(path: Path) -> tuple[dict[str, Any], str]:
    found = re.match(
        r"---\n(.*?)\n---\n(.*)", path.read_text(encoding="utf-8"), re.DOTALL
    )
    assert found, f"{path.name}: no front matter"
    return yaml.safe_load(found[1]), found[2]


def test_the_bundle_has_an_index_with_its_metadata() -> None:
    assert [p.name for p in BUNDLE.iterdir() if p.name.lower() == "index.md"] == [
        "index.md"
    ]
    meta, _ = _read(BUNDLE / "index.md")
    assert meta["okf_version"] == "0.3"
    assert meta["title"]
    assert meta["description"]
    assert meta["license"] == "MIT"


@pytest.mark.parametrize("path", CONCEPTS, ids=lambda path: path.stem)
def test_every_concept_says_what_it_is_and_when_it_was_checked(path: Path) -> None:
    meta, body = _read(path)
    assert meta["type"] == "Observation"
    assert meta["description"].endswith(".")
    assert meta["tags"]
    assert meta.get("status", "stable") in ("draft", "stable", "deprecated")
    # No person signs these pages, so none claims the human-reviewed tier.
    for check in meta["verified"]:
        assert check["by"] in ("process:live-observation", "process:ci-run")
        assert isinstance(check["at"], date)
        assert check["at"].isoformat() in body
    assert body.lstrip().startswith(f"# {meta['title']}\n")


def test_the_index_lists_every_concept_with_its_own_description() -> None:
    _, body = _read(BUNDLE / "index.md")
    entries = re.findall(r"^\* \[(.+?)\]\((.+?)\) - (.+)$", body, re.MULTILINE)
    assert entries == [
        (_read(p)[0]["title"], p.name, _read(p)[0]["description"]) for p in CONCEPTS
    ]
