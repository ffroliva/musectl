"""Both ``llms.txt`` files name every command and no other; the README names every group."""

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


def test_the_readme_names_every_command_group() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    groups = {leaf.split(" ")[0] for leaf in leaf_commands(build_parser())}
    missing = [g for g in groups if not re.search(rf"`musectl {g}(?![\w-])", text)]
    assert sorted(missing) == []


@pytest.mark.parametrize(
    ("name", "caution"),
    [
        ("README.md", "untrusted"),
        ("README.pt-BR.md", "não confiável"),
        ("README.zh-CN.md", "不可信"),
        ("llms.txt", "untrusted"),
        ("docs/llms.txt", "untrusted"),
    ],
)
def test_the_page_offers_chat_with_its_caution(name: str, caution: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    assert "`musectl chat send" in text
    assert caution in text
