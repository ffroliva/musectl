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


@pytest.mark.skipif(shutil.which("gitleaks") is None, reason="needs gitleaks")
def test_the_real_scanner_reads_the_staged_change(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    token = (
        "ghp_" + "x7Kq2Lm9Zt4Vb8Nc1Rd6Wf3Hj5Ps0Gy2Ua4E"
    )  # split: no scan of this file finds it
    (tmp_path / "settings.txt").write_text(f"token = {token}\n", encoding="utf-8")
    hook = ["sh", HOOK.as_posix()]
    assert subprocess.run(hook, check=False, cwd=tmp_path).returncode == 0  # not staged
    subprocess.run(["git", "add", "settings.txt"], check=True, cwd=tmp_path)
    done = subprocess.run(
        hook, check=False, cwd=tmp_path, capture_output=True, text=True
    )
    assert done.returncode == 1
    assert "settings.txt" in done.stdout
    assert token not in done.stdout + done.stderr


def test_a_missing_scanner_is_said_and_does_not_stop_the_commit() -> None:
    hook = HOOK.read_text(encoding="utf-8")
    missing = hook.split("if command -v gitleaks", 1)[1].split("\nfi\n", 1)[0]
    assert "gitleaks is not installed" in missing.split("else", 1)[1]
    assert "exit" not in missing
