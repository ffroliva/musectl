"""The translated READMEs repeat the commands and links of the English one, never their own."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("README.pt-BR.md", "README.zh-CN.md")


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _facts(text: str) -> set[str]:
    """The fenced blocks, the code spans and the link targets of a page."""
    blocks = re.findall(r"^```\w+\n.*?^```$", text, re.DOTALL | re.MULTILINE)
    prose = re.sub(r"^```.*?^```$", "", text, flags=re.DOTALL | re.MULTILINE)
    return {
        *blocks,
        *re.findall(r"`([^`\n]+)`", prose),
        *re.findall(r"\]\(([^)]+)\)", prose),
        *re.findall(r'(?:href|src|srcset)="([^"]+)"', prose),
    }


@pytest.mark.parametrize("name", NAMES)
def test_a_translation_states_no_command_or_link_the_english_page_lacks(
    name: str,
) -> None:
    text, english = _read(name), _read("README.md")

    assert "/blob/develop/README.md)" in text  # the page that prevails
    assert f"/blob/develop/{name})" in english
    own = {
        fact for fact in _facts(text) if not fact.endswith("/blob/develop/README.md")
    }
    assert own - _facts(english) == set()
    assert len([fact for fact in own if fact.startswith("```")]) == 3
