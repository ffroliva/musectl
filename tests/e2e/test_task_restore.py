"""The restore step of the live task test, checked offline against a list that lags."""

from __future__ import annotations

from typing import Any

import pytest

from tests.e2e.task_restore import MAY_BE_PAUSED, pause_and_resume


class Muse:
    """One task; ``GET /tasks`` shows a pause only after ``lag`` waits."""

    def __init__(self, lag: int = 0, resumes: bool = True) -> None:
        self.on = True
        self.lag = lag
        self.resumes = resumes
        self.waits = 0
        self.calls: list[str] = []

    def shown(self) -> bool:
        return self.on or self.waits < self.lag

    def wait(self) -> None:
        self.waits += 1

    def run(self, argv: list[str]) -> tuple[int, dict[str, Any]]:
        self.calls.append(argv[1])
        if argv[1] == "list":
            return 0, {"tasks": [{"id": "secret-id", "enabled": self.shown()}]}
        assert argv[2:] == ["secret-id", "--yes"]
        wanted = argv[1] == "resume"
        if self.shown() is wanted:
            return 0, {"changed": False}
        self.on = wanted and self.resumes
        return (0, {"changed": True}) if self.shown() is wanted else (44, {})


def test_a_task_is_paused_and_resumed() -> None:
    muse = Muse()
    pause_and_resume(muse.run, "secret-id", muse.wait)
    assert (muse.on, muse.calls, muse.waits) == (True, ["pause", "resume"], 0)


@pytest.mark.parametrize(
    ("muse", "on"),
    [(Muse(lag=3), True), (Muse(lag=99), False), (Muse(resumes=False), False)],
    ids=["late", "never shown", "not resumed"],
)
def test_a_task_that_may_be_paused_never_passes(muse: Muse, on: bool) -> None:
    with pytest.raises(pytest.fail.Exception) as raised:
        pause_and_resume(muse.run, "secret-id", muse.wait)
    assert str(raised.value) == MAY_BE_PAUSED
    assert (muse.on, muse.calls[-1]) == (on, "resume")
    assert muse.waits <= 5


def test_a_crashed_pause_is_followed_by_a_resume() -> None:
    muse = Muse()

    def run(argv: list[str]) -> tuple[int, dict[str, Any]]:
        answer = muse.run(argv)
        if argv[1] == "pause":
            raise ValueError("no JSON")
        return answer

    with pytest.raises(pytest.fail.Exception, match="may still be paused"):
        pause_and_resume(run, "secret-id", muse.wait)
    assert muse.on is True


def test_already_on_after_a_confirmed_pause_never_passes() -> None:
    """The list can show the old state again, so `resume` sends nothing and exits 0."""

    def run(argv: list[str]) -> tuple[int, dict[str, Any]]:
        return 0, {"changed": argv[1] == "pause"}

    with pytest.raises(pytest.fail.Exception, match="may still be paused"):
        pause_and_resume(run, "secret-id", lambda: None)


def test_a_crashed_list_is_followed_by_a_resume() -> None:
    muse = Muse(lag=1)

    def run(argv: list[str]) -> tuple[int, dict[str, Any]]:
        if argv[1] == "list":
            raise ValueError("no JSON")
        return muse.run(argv)

    with pytest.raises(pytest.fail.Exception, match="may still be paused"):
        pause_and_resume(run, "secret-id", muse.wait)
    assert (muse.on, muse.calls) == (True, ["pause", "resume"])
