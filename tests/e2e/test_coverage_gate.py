"""Gate: every CLI leaf command has a live test case."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from types import ModuleType

from musectl.cli import build_parser
from tests.e2e import test_live_commands


def leaf_commands(parser: argparse.ArgumentParser, prefix: str = "") -> Iterator[str]:
    groups = [
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    ]
    if not groups:
        if prefix:
            yield prefix
        return
    for group in groups:
        for name, child in group.choices.items():
            yield from leaf_commands(child, f"{prefix} {name}".strip())


def covered_commands(module: ModuleType) -> set[str]:
    """Collect command paths tagged on test functions in ``module``."""
    covered: set[str] = set()
    for name, value in vars(module).items():
        if (
            name.startswith("test_")
            and callable(value)
            and any(
                getattr(mark, "name", None) == "e2e"
                for mark in getattr(value, "pytestmark", ())
            )
            and "reject" not in name
            and "missing" not in name
        ):
            covered.update(getattr(value, "__e2e_commands__", ()))
    return covered


def missing_live_commands(leaves: set[str], module: ModuleType) -> set[str]:
    """Return leaf commands without a marked live-test case."""
    return leaves - covered_commands(module)


def test_every_leaf_command_has_a_live_case() -> None:
    leaves = set(leaf_commands(build_parser()))
    missing = sorted(missing_live_commands(leaves, test_live_commands))
    assert not missing, f"leaf commands without a live test: {', '.join(missing)}"


def test_every_live_command_test_is_marked_for_the_opt_in_guard() -> None:
    tests = [
        value
        for name, value in vars(test_live_commands).items()
        if name.startswith("test_") and callable(value)
    ]
    unmarked = [
        test.__name__
        for test in tests
        if not any(
            getattr(mark, "name", None) == "e2e"
            for mark in getattr(test, "pytestmark", ())
        )
    ]
    assert not unmarked, f"live tests missing the e2e guard: {', '.join(unmarked)}"
