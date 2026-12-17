"""A run longer than the suite's budget says so."""

from __future__ import annotations

import pytest

from tests.conftest import BUDGET_SECONDS, budget_warning


@pytest.mark.parametrize(
    ("seconds", "warns"),
    [(BUDGET_SECONDS, False), (BUDGET_SECONDS + 1, True)],
)
def test_only_a_run_over_the_budget_warns(seconds: float, warns: bool) -> None:
    assert BUDGET_SECONDS == 180
    assert (budget_warning(seconds) is not None) is warns


def test_an_idle_worker_takes_over_queued_tests(pytestconfig: pytest.Config) -> None:
    # The default scheduler left one worker 30 s behind the others.
    assert "--dist=worksteal" in pytestconfig.getini("addopts")
