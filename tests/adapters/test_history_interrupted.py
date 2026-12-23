"""A run whose process is gone reads as ``interrupted``; a live one never does (#68)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from musectl import configurator
from musectl.adapters import history_sqlite
from musectl.adapters.history_sqlite import SqliteHistory
from musectl.adapters.lock import FileLock
from musectl.domain.history import RunOutcome, RunStart
from musectl.domain.media import MediaKind

RUN = RunStart("image i2i", MediaKind.IMAGE, "a prompt", "cli")
OWN_END = RunOutcome(
    "interrupted",
    "interrupted",
    *[None] * 7,
    elapsed_seconds=9.0,
    usage_before=None,
    usage_after=None,  # type: ignore[misc]
)

# What a generation does: take the profile's lock, then write its row, then wait.
CHILD = """
import os, sys, time
from pathlib import Path
from musectl import configurator
from musectl.adapters.lock import FileLock
from musectl.domain.history import RunStart
from musectl.domain.media import MediaKind
root = Path(sys.argv[1])
with FileLock(root / "generate.lock"):
    configurator.history(root).start(RunStart("image i2i", MediaKind.IMAGE, "x", "cli"))
    print(os.getpid(), flush=True)
    time.sleep(60)
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    return tmp_path


def test_a_killed_run_is_interrupted_and_a_live_one_is_not(root: Path) -> None:
    with subprocess.Popen(
        [sys.executable, "-c", CHILD, str(root)], stdout=subprocess.PIPE, text=True
    ) as child:
        try:
            assert child.stdout is not None
            pid = int(child.stdout.readline())
            history = configurator.history(root)
            [live] = history.runs(10, False)
            assert (live.status, live.finished_at) == ("running", None)
            # Not child.kill(): on Windows that ends the launcher of the virtual
            # environment, and the interpreter it started lives a moment longer.
            os.kill(pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
            child.wait(10)
        finally:
            child.kill()
    before = datetime.now(UTC)
    [dead] = history.runs(10, failed_only=True)
    assert (dead.status, dead.problem_type) == ("interrupted", "interrupted")
    assert dead.finished_at is not None
    assert dead.finished_at >= before


def test_a_new_run_settles_the_dead_ones_before_it(root: Path) -> None:
    history = configurator.history(root)
    with FileLock(root / "generate.lock"):
        dead, live = history.start(RUN), history.start(RUN)
        assert [(r.id, r.status) for r in history.runs(10, False)] == [
            (live, "running"),
            (dead, "interrupted"),
        ]


def test_without_a_running_row_reading_takes_no_lock(root: Path) -> None:
    assert configurator.history(root).runs(10, False) == []
    assert not (root / "generate.lock").exists()


def test_a_run_settled_by_a_reader_is_dated_by_its_start(root: Path) -> None:
    # It is settled when somebody looks, which may be a day after it died.
    history = configurator.history(root)
    history.start(RUN)
    assert history.runs(1, False)[0].status == "interrupted"
    now = datetime.now(UTC)
    hour = timedelta(hours=1)
    assert len(history.recent(now + hour, now - hour)) == 1
    assert history.recent(now - hour, now + hour) == []


def test_a_run_that_recorded_its_own_end_is_dated_by_it(root: Path) -> None:
    history = configurator.history(root)
    run_id = history.start(RUN)
    history.finish(run_id, OWN_END)
    now = datetime.now(UTC)
    hour = timedelta(hours=1)
    assert history.recent(now + hour, now - hour) == []
    assert len(history.recent(now - hour, now + hour)) == 1


def test_a_history_that_cannot_be_settled_is_still_listed(root: Path) -> None:
    configurator.history(root).start(RUN)

    def full_disk() -> FileLock:
        raise OSError("no space left on device")

    history = SqliteHistory(root / "history.db", "store", full_disk)
    assert history.runs(1, False)[0].status == "running"


def test_the_lock_is_free_again_while_dead_rows_are_written(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A generation that starts now must not be refused as busy.
    history = configurator.history(root)
    history.start(RUN)
    settle = history_sqlite._interrupt

    def checked(*args: object) -> None:
        with FileLock(root / "generate.lock"):
            settle(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(history_sqlite, "_interrupt", checked)
    assert history.runs(1, False)[0].status == "interrupted"


def test_a_history_without_a_lock_leaves_its_rows_alone(tmp_path: Path) -> None:
    history = SqliteHistory(tmp_path / "history.db", "store")
    history.start(RUN)
    assert history.runs(1, False)[0].status == "running"
