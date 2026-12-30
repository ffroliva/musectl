"""Both ``llms.txt`` files name every command and no other; the README names every group."""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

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


def test_the_readme_example_prints_an_emoji_through_a_windows_pipe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    example = re.search(r"^```python\n(.+?)^```$", text, re.DOTALL | re.MULTILINE)
    assert example
    answer = {"status": "ok", "reply": "Lighthouse \U0001f600", "chat": "abc"}
    done = SimpleNamespace(stdout=json.dumps(answer))

    def run(command: list[str], **_options: object) -> SimpleNamespace:
        build_parser().parse_args(
            command[1:]
        )  # an option that does not exist ends the test
        return done

    monkeypatch.setattr(subprocess, "run", run)
    pipe = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", pipe)
    exec(example[1], {})  # noqa: S102 - the example of this repository
    pipe.seek(0)
    assert json.loads(pipe.read()) == answer
