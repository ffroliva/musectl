"""One queue for every Noise request: serialised, spaced, and limited per command."""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Awaitable, Callable

from musectl.domain.problem import rate_limited

_RANDOM = (
    secrets.SystemRandom()
)  # jitter needs no secrecy; avoids a weak-random finding


class Pacer:
    """Lets one request run at a time, ``min_gap_s`` plus jitter after the last one ended.

    A command (or an MCP tool call) may make at most ``budget`` requests, retries
    included. ``backoff_s`` holds the waits before each retry of a rate-limited read.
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
        self.sleep = sleep
        self._clock = clock
        self._uniform = uniform
        self._left = budget
        self._last_end: float | None = None
        self._lock = asyncio.Lock()

    async def wait_turn(self) -> None:
        """Wait for this request's turn and take one unit of budget; hold the turn."""
        await self._lock.acquire()
        try:
            if self._left <= 0:
                raise rate_limited(
                    f"request budget of {self.budget} used up; "
                    "run the command again to continue"
                )
            if self._last_end is not None:
                due = self._last_end + self.min_gap_s + self._uniform(0, self.jitter_s)
                if (delay := due - self._clock()) > 0:
                    await self.sleep(delay)
            self._left -= 1
        except BaseException:
            self._lock.release()
            raise

    def mark_done(self) -> None:
        """End the turn taken by ``wait_turn``."""
        self._last_end = self._clock()
        self._lock.release()

    def new_run(self) -> None:
        """Give a new command its full budget."""
        self._left = self.budget
