"""A generation whose process is killed: what is left, and whether it can be sent twice."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from musectl import configurator
from musectl.adapters.profiles import profile_dir
from musectl.adapters.session_store import SessionStore
from musectl.cli import Deps, run
from tests.conftest import FakeGateway

ROOT = Path(__file__).resolve().parents[1]
ARGV = ["voice", "tts", "Said once.", "--voice", "Helio", "--profile", "home"]

# A whole command with the real lock, history and output. It stops at the named point,
# says so, and waits to be killed.
CHILD = """
import os, sys, time
from musectl import configurator
from musectl.adapters import output
from musectl.adapters.history_sqlite import SqliteHistory
from musectl.cli import Deps, run
from tests.conftest import FakeGateway

point, *argv = sys.argv[1:]

def stop(*_):
    print(os.getpid(), flush=True)
    time.sleep(60)

class Gateway(FakeGateway):
    async def generate(self, turn):
        if point == "before the send":
            stop()
        return await super().generate(turn)

def half(path, data):
    with path.open("xb") as stream:
        stream.write(data[: len(data) // 2])
        stream.flush()
        stop()

if point == "before the row":
    SqliteHistory.start = stop
if point == "half a file":
    output._create = half
if point == "before the row is closed":
    SqliteHistory.finish = stop
configurator.use_profile("home")
real = configurator.default_deps()
sys.exit(run(argv, Deps(Gateway(), real.lock, real.history)))
"""


def _kill_at(point: str, argv: list[str]) -> None:
    """Run ``argv`` in a child and kill it, by its own process id, at ``point``."""
    with subprocess.Popen(
        [sys.executable, "-c", CHILD, point, *argv],
        stdout=subprocess.PIPE,
        text=True,
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
    ) as child:
        try:
            assert child.stdout is not None
            # Its own id: on Windows a virtual environment starts the interpreter as
            # a second process.
            pid = int(child.stdout.readline())
            os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
            child.wait(timeout=30)
        finally:
            child.kill()


@pytest.mark.parametrize(
    ("point", "recorded", "share_of_file"),
    [
        ("before the row", False, 0),
        ("before the send", True, 0),
        ("half a file", True, 0.5),
        ("before the row is closed", True, 1),
    ],
)
def test_a_killed_generation_is_never_sent_twice_by_itself(
    point: str,
    recorded: bool,
    share_of_file: float,
    tmp_path: Path,
    gateway: FakeGateway,
    capsys: pytest.CaptureFixture[str],
) -> None:
    SessionStore(profile_dir(configurator.home(), "home")).save({"cookies": []})
    argv = [*ARGV, "--out-dir", str(tmp_path)]

    _kill_at(point, argv)

    left = [path.stat().st_size for path in tmp_path.iterdir()]
    assert left == ([int(len(gateway.media) * share_of_file)] if share_of_file else [])
    configurator.use_profile("home")
    real = configurator.default_deps()
    deps = Deps(gateway, real.lock, real.history)
    rows = [(row.status, row.path) for row in real.history.runs(10, False)]
    assert rows == ([("interrupted", None)] if recorded else [])

    # The lock is free, so what stops the second command is the record alone.
    assert run(argv, deps) == (2 if recorded else 0)
    assert ("duplicate-prompt" in capsys.readouterr().err) is recorded
    assert len(gateway.turns) == (0 if recorded else 1)
    assert run([*argv, "--repeat"], deps) == 0
