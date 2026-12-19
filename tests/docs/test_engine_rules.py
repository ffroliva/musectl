"""docs/ENGINE_RULES.md names tests that exist; every rule has one or an issue."""

from __future__ import annotations

import ast
import re

from conftest import ROOT

PAGE = ROOT / "docs" / "ENGINE_RULES.md"
# A parametrised id is named by its function; a "[case]" suffix is not checked.
_TEST_ID = re.compile(r"\b(tests/[\w/]+\.py)((?:::\w+)*::test_\w+)")
_ISSUE_LINK = re.compile(r"https://github\.com/ffroliva/musectl/issues/\d+")


def _defined(source: str, names: list[str]) -> bool:
    """Whether ``names``, any classes and then a function, are defined."""
    body = ast.parse(source).body
    for name in names[:-1]:
        classes = [n for n in body if isinstance(n, ast.ClassDef) and n.name == name]
        if not classes:
            return False
        body = classes[-1].body
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    return any(isinstance(n, functions) and n.name == names[-1] for n in body)


def missing_tests(page: str) -> list[str]:
    bad = []
    for file, ids in _TEST_ID.findall(page):
        path = ROOT / file
        names = ids.split("::")[1:]
        if not path.is_file() or not _defined(path.read_text("utf-8"), names):
            bad.append(file + ids)
    return bad


def rules(page: str) -> list[tuple[str, str]]:
    """Each rule heading with its body, a repeated number included."""
    parts = re.split(r"^## (Rule \d+)\b.*$", page, flags=re.MULTILINE)
    return [
        (title, re.split(r"^## ", body, flags=re.MULTILINE)[0])
        for title, body in zip(parts[1::2], parts[2::2], strict=True)
    ]


def titles(page: str) -> list[str]:
    return [title for title, _ in rules(page)]


def unbacked_rules(page: str) -> list[str]:
    return [
        title
        for title, body in rules(page)
        if not _TEST_ID.search(body)
        and not ("not yet mechanised" in body.lower() and _ISSUE_LINK.search(body))
    ]


def test_the_page_states_the_ten_rules() -> None:
    assert titles(PAGE.read_text("utf-8")) == [f"Rule {n}" for n in range(1, 11)]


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


def test_a_test_inside_a_class_is_looked_up_there(tmp_path, monkeypatch) -> None:
    (tmp_path / "tests").mkdir()
    source = "class TestA:\n    def test_b(self): ...\n"
    (tmp_path / "tests" / "test_x.py").write_text(source, "utf-8")
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    here = "tests/test_x.py"
    assert not missing_tests(f"{here}::TestA::test_b")
    stale = [f"{here}::TestA::test_gone", f"{here}::TestGone::test_b"]
    assert missing_tests(" ".join([*stale, f"{here}::test_b"])) == [
        *stale,
        f"{here}::test_b",
    ]


def test_a_repeated_rule_heading_is_reported() -> None:
    stale = "## Rule 1: a\n\nProse only.\n\n## Rule 1: b\n\ntests/a.py::test_b\n"
    assert titles(stale) == ["Rule 1", "Rule 1"]
    assert unbacked_rules(stale) == ["Rule 1"]


def test_the_pull_request_template_asks_for_the_engine_rules() -> None:
    template = (ROOT / ".github/pull_request_template.md").read_text("utf-8")
    assert re.search(r"^Engine rules touched:", template, re.MULTILINE)


def test_a_rule_with_neither_a_test_nor_an_issue_is_reported() -> None:
    stale = (
        "## Rule 1: a\n\nProse only.\n\n"
        "## Rule 2: b\n\nNot yet mechanised.\n\n"
        "## Rule 3: c\n\nNot yet mechanised: "
        "https://github.com/ffroliva/musectl/issues/1\n\n"
        "## Related issues\n\ntests/a.py::test_b\n"
    )
    assert unbacked_rules(stale) == ["Rule 1", "Rule 2"]
