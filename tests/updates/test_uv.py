"""The uv adapter; ``tests/e2e`` runs the real one."""

from __future__ import annotations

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
            "[tool]\nentrypoints = ["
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

    def run(command: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[str]:
        ran.append(command)
        return subprocess.CompletedProcess(command, 3)

    monkeypatch.setattr(_uv.subprocess, "run", run)
    installation = _uv.uv_installation()

    assert installation.upgrade() == 3
    assert installation.download_browser() is False
    assert ran == [
        ("/bin/uv", "tool", "upgrade", "musectl"),
        (sys.executable, "-P", "-m", "playwright", "install", "chromium"),
    ]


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


def test_an_installation_without_one_of_its_commands_does_not_work(
    tmp_path: Path,
) -> None:
    assert _uv.UvInstallation("uv", ()).working_version() is not None
    assert _uv.UvInstallation("uv", (tmp_path / "gone",)).working_version() is None


def test_a_file_in_the_current_folder_is_not_imported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "json.py").write_text("raise SystemExit(9)", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert _uv.UvInstallation("uv", ()).working_version() is not None


def test_the_working_version_comes_from_a_new_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installation = _uv.UvInstallation("uv", ())

    assert installation.working_version() == _uv.distribution("musectl").version
    monkeypatch.setattr(_uv, "_PROBE", "import musectl.no_such_module")
    assert installation.working_version() is None
