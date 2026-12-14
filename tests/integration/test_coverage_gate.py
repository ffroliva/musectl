"""Gate: every leaf command in ``build_parser()`` must have an integration test."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from types import ModuleType

from musectl.cli import build_parser
from tests.integration import test_commands


def leaf_commands(parser: argparse.ArgumentParser, prefix: str = "") -> Iterator[str]:
    """Yield the space-separated path of every leaf command under ``parser``."""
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
    """Collect leaf command paths tagged on ``test_*`` functions in ``module``."""
    covered: set[str] = set()
    for name, value in vars(module).items():
        if name.startswith("test_") and callable(value):
            covered.update(getattr(value, "__integration_commands__", ()))
    return covered


def test_every_leaf_command_has_an_integration_case() -> None:
    leaves = set(leaf_commands(build_parser()))
    covered = covered_commands(test_commands)
    missing = sorted(leaves - covered)
    assert not missing, (
        f"leaf commands without an integration test: {', '.join(missing)}"
    )
    extra = sorted(covered - leaves)
    assert not extra, f"integration tests name unknown commands: {', '.join(extra)}"
