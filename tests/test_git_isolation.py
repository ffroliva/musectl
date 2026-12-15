"""Tests never act on a repository named by the environment (as `git rebase --exec` exports)."""

import os

from tests.conftest import REPOSITORY_VARIABLES


def test_no_test_inherits_a_repository_from_the_environment() -> None:
    assert [name for name in REPOSITORY_VARIABLES if name in os.environ] == []
