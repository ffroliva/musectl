"""docs/ENGINE_RULES.md names tests that exist; every rule has one or an issue."""

from __future__ import annotations

import ast
import re

from conftest import ROOT

PAGE = ROOT / "docs" / "ENGINE_RULES.md"
# A parametrised id is named by its function; a "[case]" suffix is not checked.
_TEST_ID = re.compile(r"\b(tests/[\w/]+\.py)::(test_\w+)")
_ISSUE_LINK = re.compile(r"https://github\.com/ffroliva/musectl/issues/\d+")


def _defined(source: str) -> set[str]:
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    return {n.name for n in ast.parse(source).body if isinstance(n, functions)}


def missing_tests(page: str) -> list[str]:
    bad = []
    for file, name in _TEST_ID.findall(page):
        path = ROOT / file
        if not path.is_file() or name not in _defined(path.read_text("utf-8")):
            bad.append(f"{file}::{name}")
    return bad


def rules(page: str) -> dict[str, str]:
    parts = re.split(r"^## (Rule \d+)\b.*$", page, flags=re.MULTILINE)
    return {
        title: re.split(r"^## ", body, flags=re.MULTILINE)[0]
        for title, body in zip(parts[1::2], parts[2::2], strict=True)
    }


def unbacked_rules(page: str) -> list[str]:
    return [
        title
        for title, body in rules(page).items()
        if not _TEST_ID.search(body)
        and not ("not yet mechanised" in body.lower() and _ISSUE_LINK.search(body))
    ]


def test_the_page_states_the_ten_rules() -> None:
    assert list(rules(PAGE.read_text("utf-8"))) == [f"Rule {n}" for n in range(1, 11)]


def test_every_named_test_exists() -> None:
    page = PAGE.read_text("utf-8")
    assert _TEST_ID.search(page)
    assert not missing_tests(page)


def test_every_rule_names_a_test_or_a_tracking_issue() -> None:
    assert not unbacked_rules(PAGE.read_text("utf-8"))


def test_a_renamed_or_removed_test_is_reported() -> None:
    here = "tests/docs/test_engine_rules.py"
    stale = f"{here}::test_that_was_renamed tests/gone.py::test_x {here}::missing_tests"
    assert missing_tests(stale) == [
        f"{here}::test_that_was_renamed",
        "tests/gone.py::test_x",
    ]
    assert not missing_tests(f"{here}::test_every_named_test_exists[case]")


def test_a_rule_with_neither_a_test_nor_an_issue_is_reported() -> None:
    stale = (
        "## Rule 1: a\n\nProse only.\n\n"
        "## Rule 2: b\n\nNot yet mechanised.\n\n"
        "## Rule 3: c\n\nNot yet mechanised: "
        "https://github.com/ffroliva/musectl/issues/1\n\n"
        "## Related issues\n\ntests/a.py::test_b\n"
    )
    assert unbacked_rules(stale) == ["Rule 1", "Rule 2"]
