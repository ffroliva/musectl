"""One queue for every Noise request: serialised, spaced, and limited per command."""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from musectl.domain.problem import rate_limited

# Jitter needs no secrecy; the system source avoids a weak-random finding.
_RANDOM = secrets.SystemRandom()


class Pacer:
    """Lets one request run at a time, ``min_gap_s`` plus jitter after the last one ended.

    A command may make at most ``budget`` requests, retries included; ``run()`` gives
    the code inside it (one MCP tool call) a budget of its own. ``backoff_s`` holds the
    waits before each retry of a read answered with 503, which ``back_off`` imposes on
    every caller; the first also follows a 429, and a 503 to a change: neither is retried.
    """

    def __init__(
        self,
        min_gap_s: float = 0.4,
        jitter_s: float = 0.6,
        budget: int = 500,
        backoff_s: tuple[float, ...] = (2.0, 5.0, 15.0),
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        uniform: Callable[[float, float], float] = _RANDOM.uniform,
    ) -> None:
        self.min_gap_s = min_gap_s
        self.jitter_s = jitter_s
        self.budget = budget
        self.backoff_s = backoff_s
        self._sleep = sleep
        self._clock = clock
        self._uniform = uniform
        self._left = [budget]  # the process-wide budget, outside any run()
        self._run: ContextVar[list[int] | None] = ContextVar("pacer_run", default=None)
        self._last_end: float | None = None
        self._not_before = 0.0
        self._lock = asyncio.Lock()

    async def wait_turn(self) -> None:
        """Wait for this request's turn and take one unit of budget; hold the turn."""
        await self._lock.acquire()
        try:
            left = self._run.get() or self._left
            if left[0] <= 0:
                raise rate_limited(
                    f"request budget of {self.budget} used up; "
                    "run the command again to continue"
                )
            due = self._not_before
            if self._last_end is not None:
                gap = self.min_gap_s + self._uniform(0, self.jitter_s)
                due = max(due, self._last_end + gap)
            if (delay := due - self._clock()) > 0:
                await self._sleep(delay)
            left[0] -= 1
        except BaseException:
            self._lock.release()
            raise

    def mark_done(self) -> None:
        """End the turn taken by ``wait_turn``."""
        self._last_end = self._clock()
        self._lock.release()

    async def pause(self, delay: float) -> None:
        """Wait inside the turn already held; ``wait_turn`` there would deadlock."""
        await self._sleep(delay)

    def back_off(self, delay: float) -> None:
        """Start no request, from any caller, for ``delay`` seconds from now."""
        self._not_before = max(self._not_before, self._clock() + delay)

    @contextmanager
    def run(self) -> Iterator[None]:
        """Give the requests made inside a fresh budget of their own."""
        token = self._run.set([self.budget])
        try:
            yield
        finally:
            self._run.reset(token)
