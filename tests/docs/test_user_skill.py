"""The skill that ships to users names only what this version of musectl has."""

from __future__ import annotations

import argparse
import re
import shlex
from importlib.metadata import version
from pathlib import Path

import pytest
from packaging.version import Version

from musectl.cli import build_parser
from musectl.domain.problem import ALL_KINDS

SKILL = (
    Path(__file__).resolve().parents[2] / "plugins/musectl/skills/musectl/SKILL.md"
).read_text(encoding="utf-8")


def _unknown(line: str) -> list[str]:
    """The words of one ``musectl ...`` line that ``--help`` does not list."""
    parser, unknown = build_parser(), []
    for word in shlex.split(line)[1:]:
        groups = [
            a for a in parser._actions if isinstance(a, argparse._SubParsersAction)
        ]
        if word.startswith("-"):
            if word not in parser._option_string_actions:
                unknown.append(word)
        elif groups and not word.startswith("<"):
            if word not in groups[0].choices:
                return [*unknown, word]
            parser = groups[0].choices[word]
    return unknown


def _lines() -> list[str]:
    """Every command in backticks, with ``a|b`` written out."""
    found = []
    for code in re.findall(r"`(?:uvx )?(musectl [^`]+)`", SKILL.replace("\n  ", " ")):
        words = code.split()
        choices = next((w for w in words if "|" in w), None)
        found += (
            [code.replace(choices, one) for one in choices.split("|")]
            if choices
            else [code]
        )
    return found


@pytest.mark.parametrize("line", _lines())
def test_the_skill_names_only_commands_and_options_that_exist(line: str) -> None:
    assert _unknown(line) == []


@pytest.mark.parametrize(
    "line", ["musectl voice sing", "musectl docs --topic x", "musectl nope"]
)
def test_a_command_or_option_that_does_not_exist_is_noticed(line: str) -> None:
    assert _unknown(line)


def test_the_skill_states_the_version_it_describes() -> None:
    assert f"musectl {Version(version('musectl')).base_version}" in SKILL


def test_the_skill_sends_the_agent_to_the_offline_documentation() -> None:
    before = SKILL.split("## Generating")[0]
    assert "musectl_docs" in before
    assert "`musectl docs usage`" in SKILL
    assert "`error.docs`" in SKILL


def test_the_skill_describes_the_problem_object_and_exit_codes_of_this_version() -> (
    None
):
    fields = re.search(r'"error": \{("type".+?)\}', SKILL)
    assert fields
    problem = ALL_KINDS[0]("why").problem.to_dict()
    assert set(re.findall(r'"(\w+)"', fields[1])) == set(problem)
    listed = SKILL.split("typed `exit_code`:")[1].split("130 interrupted")[0]
    codes = {int(code) for code in re.findall(r"\b(\d+) [a-z]", listed)}
    assert codes
    assert codes <= {kind.exit_code for kind in ALL_KINDS}


def test_the_skill_names_only_problems_that_exist() -> None:
    named = set(re.findall(r"(?:fails with|docs) `?([a-z]+-[a-z-]+)`", SKILL))
    assert "not-logged-in" in named
    assert named <= {kind.slug for kind in ALL_KINDS}
