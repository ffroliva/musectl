"""A task change together with the wake retries and the total time limit."""

from __future__ import annotations

import asyncio

import pytest

from musectl.adapters.noise import rpc
from musectl.domain.problem import MuseProblem, NotSent
from tests.noise.test_gateway_waking import _Waking

_PAUSE = ("POST", "/api/tasks/frost/pause")


def _write(waking: _Waking) -> MuseProblem | None:
    try:
        asyncio.run(waking.gateway.write("task_change", suffix="/frost/pause"))
    except MuseProblem as error:
        return error
    return None


def _posts(fake_hatch) -> int:
    return sum((r.verb, r.path) == _PAUSE for r in fake_hatch.received)


@pytest.mark.parametrize("refusals", [1, 2])
def test_a_change_leaves_once_after_refused_connections(fake_hatch, refusals) -> None:
    waking = _Waking(fake_hatch, *[502] * refusals, None)
    fake_hatch.routes[_PAUSE] = lambda _: (200, b"{}")
    assert _write(waking) is None
    assert waking.received_at_dial == [0] * (refusals + 1)
    assert _posts(fake_hatch) == 1


def test_a_change_that_never_connects_is_not_sent(fake_hatch) -> None:
    waking = _Waking(fake_hatch, 502, 502, 502, None)
    assert isinstance(_write(waking), NotSent)
    assert _posts(fake_hatch) == 0


@pytest.mark.parametrize("refusals", [0, 1])
def test_a_change_whose_reply_passes_the_limit_is_unconfirmed(
    fake_hatch, monkeypatch, refusals
) -> None:
    waking = _Waking(fake_hatch, *[502] * refusals, None, None, None)
    fake_hatch.gap_s = 0.02
    fake_hatch.routes[_PAUSE] = lambda _: [b"x"] * 50
    kw = rpc.call.__kwdefaults__
    assert kw is not None
    assert kw["timeout_s"] == 60.0
    monkeypatch.setitem(kw, "timeout_s", 0.3)
    error = _write(waking)
    assert error is not None
    assert not isinstance(error, NotSent)
    assert error.problem.type.endswith("#write-unconfirmed")
    assert _posts(fake_hatch) == 1
    assert waking.dials == refusals + 1
