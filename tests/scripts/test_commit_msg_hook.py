"""The commit-msg hook runs where ``python3`` is absent or a store stub."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AI_TRAILER = "Co-Authored-By: Claude <noreply@anthropic.com>"


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX shell")
@pytest.mark.parametrize(
    ("message", "accepted"),
    [("fix: a change\n", True), (f"fix: a change\n\n{AI_TRAILER}\n", False)],
    ids=["clean", "ai-trailer"],
)
def test_commit_msg_hook_does_not_need_python3(
    tmp_path: Path, message: str, accepted: bool
) -> None:
    stub = tmp_path / "python3"
    stub.write_text("#!/bin/sh\nexit 9\n", encoding="utf-8", newline="\n")
    stub.chmod(0o755)
    message_file = tmp_path / "COMMIT_EDITMSG"
    message_file.write_text(message, encoding="utf-8", newline="\n")
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}

    done = subprocess.run(
        ["sh", ".githooks/commit-msg", message_file.as_posix()],
        check=False,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )

    assert done.returncode != 9, "the hook ran python3"
    assert (done.returncode == 0) is accepted, done.stderr
