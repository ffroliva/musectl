"""The one-line installers, run against a stub ``uv``. CI runs them for real (first-run)."""

from __future__ import annotations

import os
import subprocess
import sys
import venv
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[1] / "docs"
WINDOWS = sys.platform == "win32"

SH_UV = """#!/bin/sh
echo "uv $*" >> "$STUB_LOG"
case "$*" in
    "tool dir") echo "$STUB_HOME/tools" ;;
    "tool dir --bin") echo "${STUB_BIN:-$STUB_HOME/bin}" ;;
    *) exit "${STUB_UV_EXIT:-0}" ;;
esac
"""
SH_TOOL = """#!/bin/sh
echo "$(basename "$0") $*" >> "$STUB_LOG"
[ "$(basename "$0")" != python ] || exit "${STUB_PYTHON_EXIT:-0}"
"""
# A function wins over a program of the same name, so no uv.exe is needed.
PS_STUB = """
function uv {
    Add-Content $env:STUB_LOG "uv $args"
    $global:LASTEXITCODE = 0
    if ("$args" -eq 'tool dir') { "$env:STUB_HOME\\tools" }
    elseif ("$args" -eq 'tool dir --bin') { if ($env:STUB_BIN) { $env:STUB_BIN } else { "$env:STUB_HOME\\bin" } }
    else { $global:LASTEXITCODE = [int]$env:STUB_UV_EXIT }
}
function Join-Path($a, $b) {
    if ($b -like '*python.exe') { return 'Invoke-StubPython' }
    if ($b -eq 'musectl.exe') {
        if ($env:STUB_NO_MUSECTL) { return 'no-such-program' }
        return 'Invoke-StubMusectl'
    }
    "$a\\$b"
}
function Invoke-StubPython {
    Add-Content $env:STUB_LOG "python $args"; $global:LASTEXITCODE = [int]$env:STUB_PYTHON_EXIT
}
function Invoke-StubMusectl { Add-Content $env:STUB_LOG "musectl $args"; $global:LASTEXITCODE = 0 }
"""


def _install(
    tmp_path: Path, **extra: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    log = tmp_path / "log"
    log.touch()
    env = os.environ | {
        "STUB_LOG": str(log),
        "STUB_HOME": str(tmp_path),
        "HOME": str(tmp_path),
    }
    env = {
        k: v
        for k, v in env.items()
        if k not in ("XDG_BIN_HOME", "MUSECTL_INSTALL_SPEC")
    }
    env |= extra
    if WINDOWS:
        script = PS_STUB + (DOCS / "install.ps1").read_text(encoding="ascii")
        script += '\nSet-Content "$env:STUB_HOME\\path-after" $env:Path\n'
        runner = tmp_path / "run.ps1"
        runner.write_text(script, encoding="ascii")
        command = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(runner),
        ]
    else:
        for path, body in (
            (".local/bin/uv", SH_UV),
            ("tools/musectl/bin/python", SH_TOOL),
            ("bin/musectl", SH_TOOL),
            (".local/bin/musectl", SH_TOOL),
        ):
            if path.endswith("/musectl") and "STUB_NO_MUSECTL" in extra:
                continue
            stub = tmp_path / path
            stub.parent.mkdir(parents=True, exist_ok=True)
            stub.write_text(body, encoding="ascii")
            stub.chmod(0o755)
        command = ["sh", str(DOCS / "install.sh")]
    done = subprocess.run(
        command, env=env, capture_output=True, text=True, timeout=60, check=False
    )
    return done, log.read_text(encoding="utf-8").splitlines()


def test_installs_musectl_then_its_own_chromium_and_never_signs_in(
    tmp_path: Path,
) -> None:
    done, calls = _install(tmp_path)

    assert done.returncode == 0, done.stderr
    assert [call for call in calls if "tool dir" not in call] == [
        "uv tool install --upgrade --reinstall musectl",
        "python -m playwright install chromium",
        "musectl --version",
    ]
    assert "DISCLAIMER.md" in done.stdout
    assert "musectl auth login" in done.stdout


def test_installs_the_requested_version(tmp_path: Path) -> None:
    _, calls = _install(tmp_path, MUSECTL_INSTALL_SPEC="musectl==0.5.0")

    assert "uv tool install --upgrade --reinstall musectl==0.5.0" in calls


def test_a_repair_keeps_the_timings_extra(tmp_path: Path) -> None:
    receipt = tmp_path / "tools" / "musectl" / "uv-receipt.toml"
    receipt.parent.mkdir(parents=True)
    receipt.write_text(
        '[tool]\nrequirements = [{ name = "musectl", extras = ["timings"] }]\n',
        encoding="ascii",
    )

    _, calls = _install(tmp_path)

    assert "uv tool install --upgrade --reinstall musectl[timings]" in calls


@pytest.mark.skipif(not WINDOWS, reason="only Windows locks a running file")
def test_a_copy_in_use_is_left_alone(tmp_path: Path) -> None:
    copy = tmp_path / "tools" / "musectl"
    venv.create(copy, with_pip=False)
    running = subprocess.Popen(
        [str(copy / "Scripts" / "python.exe"), "-c", "input()"], stdin=subprocess.PIPE
    )
    try:
        done, calls = _install(tmp_path, STUB_HOME=tmp_path.as_posix())
    finally:
        running.communicate(b"\n", timeout=30)

    assert done.returncode != 0
    assert "musectl is running" in " ".join(done.stderr.split())
    assert not any("install" in call for call in calls)


@pytest.mark.parametrize(
    ("broken", "message"),
    [
        ("STUB_UV_EXIT", "uv could not install musectl"),
        ("STUB_PYTHON_EXIT", "could not download Chromium"),
    ],
)
def test_a_failed_step_stops_the_install_and_is_named(
    tmp_path: Path, broken: str, message: str
) -> None:
    done, calls = _install(tmp_path, **{broken: "3"})

    assert done.returncode != 0
    assert message in " ".join(done.stderr.split())
    if broken == "STUB_UV_EXIT":
        assert "pipx uninstall musectl" in " ".join(done.stderr.split())
    assert "Installed." not in done.stdout
    assert not any(call.startswith("musectl") for call in calls)


def test_a_missing_program_is_not_reported_as_installed(tmp_path: Path) -> None:
    done, _ = _install(tmp_path, STUB_NO_MUSECTL="1")

    assert done.returncode != 0
    assert "musectl does not start" in " ".join(done.stderr.split())
    assert "Installed." not in done.stdout


def test_a_command_folder_missing_from_the_path_is_named(tmp_path: Path) -> None:
    """Also when it is the default folder, which the script itself puts on PATH."""
    default = (Path.home() if WINDOWS else tmp_path) / ".local" / "bin"
    folders = os.environ["PATH"].split(os.pathsep)
    path = os.pathsep.join(f for f in folders if Path(f) != default)

    done, _ = _install(tmp_path, STUB_BIN=str(default), PATH=path)

    assert "does not find musectl, run: uv tool update-shell" in done.stdout


def test_a_command_folder_on_the_path_is_not_mentioned(tmp_path: Path) -> None:
    on_path = os.pathsep.join([str(tmp_path / "bin"), os.environ["PATH"]])

    done, _ = _install(tmp_path, PATH=on_path)

    assert "update-shell" not in done.stdout


@pytest.mark.skipif(not WINDOWS, reason="install.sh runs in a process of its own")
def test_the_path_of_the_window_is_left_as_it_was(tmp_path: Path) -> None:
    """Otherwise a second run finds the folder there and drops the hint."""
    _install(tmp_path)

    after = (tmp_path / "path-after").read_text(encoding="mbcs")
    assert after.rstrip("\n") == os.environ["PATH"]


def test_a_download_cut_short_runs_nothing() -> None:
    lines = (DOCS / "install.sh").read_text(encoding="ascii").splitlines()

    assert lines[-1] == "main"
    assert lines.count("main") == 1
