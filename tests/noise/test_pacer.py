from __future__ import annotations

import asyncio

import pytest

from musectl.adapters.noise.pacer import Pacer
from musectl.domain.problem import PROBLEM_BASE, MuseProblem
from tests.pacing import FakeClock, clocked_pacer, quiet_pacer


async def _turn(pacer: Pacer) -> None:
    await pacer.wait_turn()
    pacer.mark_done()


def test_wait_turn_spaces_requests_by_gap_plus_jitter() -> None:
    clock = FakeClock()
    pacer = clocked_pacer(clock)

    async def two_requests() -> None:
        await _turn(pacer)
        clock.now += 0.1
        await _turn(pacer)

    asyncio.run(two_requests())
    assert clock.slept == [pytest.approx(0.4 + 0.3 - 0.1)]


def test_no_wait_once_the_gap_has_passed() -> None:
    clock = FakeClock()
    pacer = clocked_pacer(clock)

    async def two_requests() -> None:
        await _turn(pacer)
        clock.now += 5
        await _turn(pacer)

    asyncio.run(two_requests())
    assert clock.slept == []


def test_concurrent_callers_are_serialised() -> None:
    pacer = quiet_pacer()
    order: list[str] = []

    async def worker(name: str) -> None:
        await pacer.wait_turn()
        order.append(f"{name} start")
        await asyncio.sleep(0)
        order.append(f"{name} end")
        pacer.mark_done()

    async def both() -> None:
        await asyncio.gather(worker("a"), worker("b"))

    asyncio.run(both())
    assert order == ["a start", "a end", "b start", "b end"]


def test_budget_exhausted_raises_rate_limited() -> None:
    pacer = quiet_pacer(budget=2)

    async def three_requests() -> None:
        await _turn(pacer)
        await _turn(pacer)
        await _turn(pacer)

    pending = three_requests()
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    problem = raised.value.problem
    assert problem.type == PROBLEM_BASE + "rate-limited"
    assert problem.detail == (
        "request budget of 2 used up; run the command again to continue"
    )
    assert (problem.exit_code, problem.retryable) == (42, True)

    async def again() -> None:  # the refusal released the turn
        await asyncio.wait_for(pacer.wait_turn(), 1)

    pending = again()
    with pytest.raises(MuseProblem):
        asyncio.run(pending)


def test_a_run_has_its_own_budget() -> None:
    pacer = quiet_pacer(budget=1)
    asyncio.run(_turn(pacer))
    with pacer.run():
        asyncio.run(_turn(pacer))
    pending = _turn(pacer)
    with pytest.raises(MuseProblem):  # the default budget stays used up
        asyncio.run(pending)


def test_concurrent_runs_neither_share_nor_refill_a_budget() -> None:
    pacer = quiet_pacer(budget=1)
    first_done = asyncio.Event()
    second_started = asyncio.Event()
    outcomes: dict[str, str] = {}

    async def first() -> None:
        with pacer.run():
            await _turn(pacer)
            first_done.set()
            await second_started.wait()
            try:
                await _turn(pacer)
                outcomes["first"] = "sent"
            except MuseProblem:
                outcomes["first"] = "refused"

    async def second() -> None:
        await first_done.wait()
        with pacer.run():
            second_started.set()
            await _turn(pacer)
            outcomes["second"] = "sent"

    async def both() -> None:
        await asyncio.gather(first(), second())

    asyncio.run(both())
    assert outcomes == {"first": "refused", "second": "sent"}


def test_back_off_makes_every_caller_wait() -> None:
    clock = FakeClock()
    pacer = clocked_pacer(clock)

    async def two_callers() -> None:
        await _turn(pacer)
        pacer.back_off(5.0)
        await _turn(pacer)

    asyncio.run(two_callers())
    assert clock.slept == [pytest.approx(5.0)]
