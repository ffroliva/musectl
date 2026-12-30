"""The pre-commit hook stops a staged secret, and says so when it cannot look."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / ".githooks" / "pre-commit"

pytestmark = pytest.mark.skipif(
    shutil.which("sh") is None, reason="needs a POSIX shell"
)


def _commit_check(folder: Path, gitleaks_exit: int) -> subprocess.CompletedProcess[str]:
    """Run the hook in an empty repository, with a stand-in for gitleaks."""
    stub = folder / "bin" / "gitleaks"
    stub.parent.mkdir()
    stub.write_text(
        f'#!/bin/sh\necho "$@"\nexit {gitleaks_exit}\n', encoding="utf-8", newline="\n"
    )
    stub.chmod(0o755)
    subprocess.run(["git", "init", "-q", folder], check=True)
    return subprocess.run(
        ["sh", HOOK.as_posix()],
        check=False,
        cwd=folder,
        env={**os.environ, "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.mark.parametrize("found", [0, 1], ids=["clean", "secret"])
def test_a_staged_secret_stops_the_commit(tmp_path: Path, found: int) -> None:
    done = _commit_check(tmp_path, found)
    assert "git --pre-commit --staged --redact" in done.stdout
    assert done.returncode == found, done.stderr


def test_a_missing_scanner_is_said_and_does_not_stop_the_commit() -> None:
    hook = HOOK.read_text(encoding="utf-8")
    missing = hook.split("if command -v gitleaks", 1)[1].split("\nfi\n", 1)[0]
    assert "gitleaks is not installed" in missing.split("else", 1)[1]
    assert "exit" not in missing
