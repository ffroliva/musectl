"""The uv adapter; ``tests/e2e`` runs the real one."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from musectl.domain.problem import MuseProblem
from musectl.updates import _uv

LAUNCHERS = ("mctl.exe", "musectl.exe")


def _installed(
    monkeypatch: pytest.MonkeyPatch,
    prefix: Path,
    *,
    receipt: bool = True,
    requirement: str = '{ name = "musectl" }',
    direct_url: str | None = None,
    uv: str | None = "/bin/uv",
) -> None:
    if receipt:
        scripts = prefix / ("Scripts" if sys.platform == "win32" else "bin")
        monkeypatch.setattr(_uv.sys, "executable", str(scripts / "python"))
        for folder in (scripts, prefix / "on-path"):
            folder.mkdir()
            for name in LAUNCHERS:
                (folder / name).write_text(f"{folder.name} {name}", encoding="utf-8")
        (prefix / "uv-receipt.toml").write_text(
            f"[tool]\nrequirements = [{requirement}]\nentrypoints = ["
            + ", ".join(
                f"{{ name = '{Path(name).stem}', "
                f"install-path = '{(prefix / 'on-path' / name).as_posix()}' }}"
                for name in LAUNCHERS
            )
            + "]\n",
            encoding="utf-8",
        )
    found = SimpleNamespace(read_text=lambda _: direct_url)
    monkeypatch.setattr(_uv.sys, "prefix", str(prefix))
    monkeypatch.setattr(_uv.shutil, "which", lambda _: uv)
    monkeypatch.setattr(_uv, "distribution", lambda _: found)


@pytest.mark.parametrize(
    ("state", "detail"),
    [
        ({"receipt": False}, "not installed from PyPI"),
        ({"direct_url": "{}"}, "not installed from PyPI"),
        ({"uv": None}, "not on PATH"),
    ],
)
def test_a_copy_that_uv_cannot_upgrade_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: dict, detail: str
) -> None:
    _installed(monkeypatch, tmp_path, **state)

    with pytest.raises(MuseProblem) as caught:
        _uv.uv_installation()

    assert caught.value.problem.exit_code == 2
    assert detail in caught.value.problem.detail


def test_the_commands_and_their_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(monkeypatch, tmp_path)
    ran: list[tuple[str, ...]] = []
    folders: list[tuple[str, str]] = []

    def run(
        command: tuple[str, ...], *, env: dict[str, str], **_: object
    ) -> subprocess.CompletedProcess[str]:
        ran.append(command)
        folders.append((env["UV_TOOL_DIR"], env["UV_TOOL_BIN_DIR"]))
        return subprocess.CompletedProcess(command, 3)

    monkeypatch.setattr(_uv.subprocess, "run", run)
    installation = _uv.uv_installation()

    assert installation.upgrade() == 3
    assert installation.download_browser() is False
    assert ran == [
        ("/bin/uv", "tool", "upgrade", "musectl"),
        (sys.executable, "-P", "-m", "playwright", "install", "chromium"),
    ]
    # The running copy is upgraded, whatever folders the shell names now.
    assert set(folders) == {(str(tmp_path.parent), str(tmp_path / "on-path"))}


_PYTHON = f"{sys.version_info.major}.{sys.version_info.minor}"


@pytest.mark.parametrize(
    ("requirement", "command"),
    [
        ('{ name = "musectl" }', None),
        ('{ name = "musectl", specifier = ">=0.5.0,!=0.5.1" }', None),
        (
            '{ name = "musectl", specifier = "==0.5.0" }',
            f'uv tool install --python {_PYTHON} "musectl@latest"',
        ),
        (
            (
                '{ name = "musectl", extras = ["timings"], specifier = ">=0.5,<0.6" }, '
                '{ name = "six", specifier = ">=1" }, { name = "rich" }'
            ),
            (
                f'uv tool install --python {_PYTHON} --with "six>=1" --with "rich" '
                '"musectl[timings]@latest"'
            ),
        ),
        (
            (
                '{ name = "musectl", specifier = "~=0.5.0" }, '
                '{ name = "own", git = "https://example.com/own" }'
            ),
            None,  # the name alone would install another package
        ),
        ('"musectl==0.5.0"', None),  # written by uv before 0.3
    ],
)
def test_a_copy_held_to_a_version_names_the_command_that_frees_it(
    requirement: str,
    command: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _installed(monkeypatch, tmp_path, requirement=requirement)

    assert _uv.uv_installation().unpin == command


def test_a_launcher_that_the_upgrade_removed_is_put_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(monkeypatch, tmp_path)
    kept, removed = (tmp_path / "on-path" / name for name in LAUNCHERS)

    def uv_removes_one_launcher(
        command: tuple[str, ...], **_: object
    ) -> subprocess.CompletedProcess[str]:
        removed.unlink()
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(_uv.subprocess, "run", uv_removes_one_launcher)

    assert _uv.uv_installation().upgrade() == 1
    assert removed.read_text(encoding="utf-8").endswith("musectl.exe")
    assert kept.read_text(encoding="utf-8") == "on-path mctl.exe"


def _real_uv() -> str:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on PATH")
    return uv


def test_a_missing_launcher_does_not_stop_the_update_that_restores_it(
    tmp_path: Path,
) -> None:
    gone = tmp_path / "gone"

    assert _uv.UvInstallation(_real_uv(), (gone,)).working_version() is not None


def test_a_file_in_the_current_folder_is_not_imported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "json.py").write_text("raise SystemExit(9)", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert _uv.UvInstallation(_real_uv(), ()).working_version() is not None


def test_the_working_version_comes_from_a_new_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installation = _uv.UvInstallation(_real_uv(), ())

    assert installation.working_version() == _uv.distribution("musectl").version
    monkeypatch.setattr(_uv, "_PROBE", "import musectl.no_such_module")
    assert installation.working_version() is None


def test_a_copy_with_a_missing_dependency_does_not_count_as_working(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[tuple[str, ...]] = []

    def run(command: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[str]:
        ran.append(command)
        return subprocess.CompletedProcess(command, int(command[0] == "uv"), "0.6.0")

    monkeypatch.setattr(_uv.subprocess, "run", run)

    assert _uv.UvInstallation("uv", ()).working_version() is None
    assert ran[-1] == ("uv", "pip", "check", "--no-config", "--python", sys.executable)


def test_an_interrupted_upgrade_still_puts_the_launcher_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(monkeypatch, tmp_path)
    removed = tmp_path / "on-path" / LAUNCHERS[0]

    def interrupted(*_: object, **__: object) -> None:
        removed.unlink()
        raise KeyboardInterrupt

    monkeypatch.setattr(_uv.subprocess, "run", interrupted)

    installation = _uv.uv_installation()
    with pytest.raises(KeyboardInterrupt):
        installation.upgrade()
    assert removed.exists()


def test_a_launcher_that_cannot_be_put_back_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(monkeypatch, tmp_path)
    removed = tmp_path / "on-path" / LAUNCHERS[0]

    def full_disk(*_: object) -> None:
        raise OSError(28, "No space left on device")

    def run(command: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[str]:
        removed.unlink()
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(_uv.subprocess, "run", run)
    monkeypatch.setattr(_uv.shutil, "copy2", full_disk)

    installation = _uv.uv_installation()
    with pytest.raises(MuseProblem) as caught:
        installation.upgrade()
    assert caught.value.problem.type.endswith("update-failed")
    assert removed.name in caught.value.problem.detail


# A program that runs until its input ends; timeout.exe quits at once without a console.
_WAITS_FOR_INPUT = Path(os.environ.get("SYSTEMROOT", "")) / "System32" / "sort.exe"


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows locks a running file")
def test_a_copy_in_use_is_refused_before_uv_removes_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _installed(monkeypatch, tmp_path)
    program = tmp_path / "Scripts" / "musectl.exe"
    shutil.copy2(_WAITS_FOR_INPUT, program)
    monkeypatch.setattr(
        _uv, "_run", lambda *_, **__: pytest.fail("uv was started on a copy in use")
    )
    with subprocess.Popen([str(program)], stdin=subprocess.PIPE):
        installation = _uv.uv_installation()
        with pytest.raises(MuseProblem) as caught:
            installation.upgrade()
    assert caught.value.problem.exit_code == 2
    assert "musectl.exe" in caught.value.problem.detail
    assert "not `uvx musectl update`" in caught.value.problem.detail


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows locks a running file")
def test_a_package_file_shared_with_another_program_does_not_stop_the_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uv hard-links package files, so another program can hold the same file."""
    _installed(monkeypatch, tmp_path)
    program = tmp_path / "cache.exe"
    shutil.copy2(_WAITS_FOR_INPUT, program)
    os.link(program, tmp_path / "Scripts" / "shared.pyd")
    monkeypatch.setattr(_uv, "_run", lambda *_, **__: 0)
    with subprocess.Popen([str(program)], stdin=subprocess.PIPE) as other:
        assert _uv.uv_installation().upgrade() == 0
        assert other.poll() is None


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows searches the folder")
def test_a_uv_in_the_current_folder_is_not_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "uv.cmd").write_text("@exit 0", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.delenv("NODEFAULTCURRENTDIRECTORYINEXEPATH", raising=False)
    monkeypatch.setattr(_uv.sys, "prefix", str(tmp_path))
    (tmp_path / "uv-receipt.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr(
        _uv, "distribution", lambda _: SimpleNamespace(read_text=lambda _: None)
    )

    with pytest.raises(MuseProblem, match="not on PATH"):
        _uv.uv_installation()
