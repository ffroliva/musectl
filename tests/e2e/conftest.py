"""Skip every live test unless explicitly enabled."""

from __future__ import annotations

import sys

import pytest

from tests.e2e.live_guard import live_enabled, live_skip_reason


@pytest.fixture(autouse=True)
def require_live_opt_in(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("e2e") is None:
        return
    command = getattr(request.function, "__e2e_commands__", ("",))[0]
    reason = live_skip_reason(command, live_enabled(), sys.stdin.isatty())
    if reason:
        if live_enabled() == "1":
            pytest.fail(reason, pytrace=False)
        pytest.skip(reason)
