"""Pause a task and resume it, without ever ending quietly while it may be paused."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

MAY_BE_PAUSED = (
    "a task may still be paused; look at `musectl tasks list` and at the scheduled "
    "tasks on muse.ai, and resume it with `musectl tasks resume`"
)
_READS = 5

Run = Callable[[list[str]], tuple[int, dict[str, Any]]]


def pause_and_resume(run: Run, task: str, wait: Callable[[], None]) -> None:
    """Fails unless both changes were sent and read back; the text names no account data."""
    paused = resumed = False
    try:
        paused = _changed(run, "pause", task)
    finally:
        # `resume` sends nothing while the list still shows the task as on.
        try:
            if not paused:
                _wait_until_off(run, task, wait)
        finally:
            resumed = _changed(run, "resume", task)
            if not (paused and resumed):
                pytest.fail(MAY_BE_PAUSED, pytrace=False)


def _changed(run: Run, verb: str, task: str) -> bool:
    code, body = run(["tasks", verb, task, "--yes"])
    return code == 0 and body["changed"] is True


def _wait_until_off(run: Run, task: str, wait: Callable[[], None]) -> None:
    for _ in range(_READS):
        wait()
        code, body = run(["tasks", "list"])
        if code == 0 and any(
            t["id"] == task and t["enabled"] is False for t in body["tasks"]
        ):
            return
