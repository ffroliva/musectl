"""Pacers for tests: none of them waits for real."""

from __future__ import annotations

from musectl.adapters.noise.pacer import Pacer


async def no_op(_seconds: float) -> None:
    return None


def quiet_pacer(budget: int = 500) -> Pacer:
    """A pacer with no gap, no jitter and no backoff wait."""
    return Pacer(min_gap_s=0, jitter_s=0, budget=budget, sleep=no_op)


class FakeClock:
    """A monotonic clock that only moves when something sleeps on it."""

    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def clocked_pacer(clock: FakeClock, **options: object) -> Pacer:
    """A pacer on ``clock`` whose jitter is always half its range."""
    return Pacer(
        min_gap_s=0.4,
        jitter_s=0.6,
        clock=clock,
        sleep=clock.sleep,
        uniform=lambda low, high: (low + high) / 2,
        **options,  # type: ignore[arg-type]
    )
