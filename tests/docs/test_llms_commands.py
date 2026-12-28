"""Both ``llms.txt`` files name every command the parser accepts, and no other."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from musectl.cli import build_parser
from tests.integration.test_coverage_gate import leaf_commands

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("name", ["llms.txt", "docs/llms.txt"])
def test_the_command_list_matches_the_parser(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    found = re.search(r"^- Commands .*?: (.+)$", text, flags=re.MULTILINE)
    assert found
    listed = set[str]()
    for entry in re.findall(r"`([^`]+)`(?! ?\))", found[1]):
        *group, last = entry.split(" ")
        listed |= {" ".join([*group, leaf]) for leaf in last.split("|")}
    assert listed == set(leaf_commands(build_parser()))
