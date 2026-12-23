"""A stop request ends a run the way Ctrl+C does, so the history says ``interrupted``."""

from __future__ import annotations

import json
import signal
import subprocess
import sys
from pathlib import Path

from musectl import configurator
from musectl.cli import _stop_like_ctrl_c

# The real command line over a gateway that waits for ever after the prompt is sent.
CHILD = """
import asyncio, sys
from contextlib import nullcontext
from musectl import configurator
from musectl.cli import Deps, run
from tests.conftest import FakeGateway

async def wait():
    # In short steps, like the real gateway: a signal that lands just before the event
    # loop sleeps is handled only when the loop wakes.
    while True:
        await asyncio.sleep(0.05)

class Waiting(FakeGateway):
    async def generate(self, turn):
        if "--cost" in sys.argv:
            return await super().generate(turn)
        print("sent", flush=True)
        await wait()

    reads = 0

    async def read_usage(self):
        self.reads += 1
        if self.reads == 2:  # after the file is saved
            print("sent", flush=True)
            await wait()
        return await super().read_usage()

deps = Deps(Waiting(), nullcontext, configurator.history())
sys.exit(run(["voice", "tts", "hi", "--voice", "Helio", "--out-dir", *sys.argv[1:], "--json"], deps))
"""


# Ctrl+Break reaches a whole process group, so on Windows the child gets its own.
if sys.platform == "win32":
    _STOP, _NEW_GROUP = signal.CTRL_BREAK_EVENT, subprocess.CREATE_NEW_PROCESS_GROUP
else:
    _STOP, _NEW_GROUP = signal.SIGTERM, 0


def _stop(*arguments: str) -> tuple[int, str]:
    """Run the child, stop it once it waits, and return its exit code and output."""
    with subprocess.Popen(
        [sys.executable, "-c", CHILD, *arguments],
        stdout=subprocess.PIPE,
        text=True,
        cwd=Path(__file__).parents[2],
        creationflags=_NEW_GROUP,
    ) as child:
        try:
            assert child.stdout is not None
            assert child.stdout.readline() == "sent\n"
            child.send_signal(_STOP)
            out, _ = child.communicate(timeout=20)
        finally:
            child.kill()
    return child.returncode, out


def test_a_job_that_ignores_ctrl_c_keeps_its_own_way_to_stop() -> None:
    # A shell script starts `musectl ... &` with SIGINT ignored: passing SIGTERM on as
    # SIGINT would then leave no way to stop the run.
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        with _stop_like_ctrl_c():
            assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL
    finally:
        signal.signal(signal.SIGINT, before)


def test_a_stop_signal_after_the_file_is_saved_keeps_the_result(tmp_path: Path) -> None:
    code, out = _stop(str(tmp_path), "--cost")
    assert code == 0
    assert Path(json.loads(out)["path"]).is_file()
    [record] = configurator.history().runs(1, False)
    assert record.status == "ok"


def test_a_stop_signal_records_the_run_as_interrupted(tmp_path: Path) -> None:
    code, out = _stop(str(tmp_path))
    assert code == 130
    assert json.loads(out)["error"]["type"].endswith("#interrupted")
    # Read without settling: the run itself wrote its end, not this reader.
    [record] = configurator.history().runs(1, False)
    assert record.status == "interrupted"
    assert record.elapsed_seconds > 0
