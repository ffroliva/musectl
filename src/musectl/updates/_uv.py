"""An installation made with ``uv tool install musectl``."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from importlib.metadata import distribution
from pathlib import Path
from typing import Any

from musectl.domain.problem import invalid_input, update_failed

# A playwright.py or json.py in the current folder must not run in place of ours.
_NO_CURRENT_FOLDER = "-P"
# Imports the command line too: an upgrade cut short leaves readable metadata and
# modules that do not import.
_PROBE = (
    "import musectl.cli; from importlib.metadata import version; "
    "print(version('musectl'))"
)


def _run(*command: str, env: dict[str, str]) -> int:
    # Progress goes to stderr; stdout is kept for the result.
    return subprocess.run(  # noqa: S603 - fixed arguments
        command, stdin=subprocess.DEVNULL, stdout=sys.stderr, check=False, env=env
    ).returncode


def _refuse_a_copy_in_use() -> None:
    """Windows locks a running file: uv would stop at it with the copy half removed."""
    if sys.platform != "win32":
        return
    for file in Path(sys.prefix).rglob("*"):
        # This process runs on the interpreter, so that one is always in use.
        if file.suffix not in (".exe", ".pyd", ".dll") or file.stem.startswith(
            "python"
        ):
            continue
        # uv's hard link to a package file: another program may hold it, and uv can
        # still replace it.
        if file.stat().st_nlink > 1:
            continue
        try:
            file.open("r+b").close()
        except PermissionError:
            raise invalid_input(
                f"This copy of musectl is in use ({file.name}). Close every running "
                "musectl, MCP servers included, then run `musectl update`, "
                "not `uvx musectl update`."
            ) from None


def _package(requirement: dict[str, Any]) -> str:
    extras = ",".join(requirement.get("extras", ()))
    return requirement["name"] + (f"[{extras}]" if extras else "")


def _unpin(requirements: list[Any]) -> str | None:
    """``uv tool upgrade`` keeps the version limit of the install, so only this frees a copy."""
    for entry in requirements:
        # uv before 0.3 wrote text. A Git or folder source cannot be repeated by name.
        if not isinstance(entry, dict) or entry.keys() - {
            "name",
            "extras",
            "specifier",
        }:
            return None
    own = next(r for r in requirements if r["name"] == "musectl")
    if not re.search("==|~=|<", own.get("specifier", "")):
        return None
    # Without --with uv removes the packages that were added to the copy, and without
    # --python it can choose one that a dependency has no wheel for.
    added = "".join(
        f'--with "{_package(r)}{r.get("specifier", "")}" '
        for r in requirements
        if r is not own
    )
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    return f'uv tool install --python {python} {added}"{_package(own)}@latest"'


@dataclass(frozen=True)
class UvInstallation:
    uv: str
    launchers: tuple[Path, ...]
    unpin: str | None = None

    def working_version(self) -> str | None:
        probe = subprocess.run(  # noqa: S603 - fixed arguments
            (sys.executable, _NO_CURRENT_FOLDER, "-c", _PROBE),
            stdout=subprocess.PIPE,  # the reason for a failure stays on stderr
            text=True,
            check=False,
        )
        if probe.returncode != 0:
            return None
        # The command line loads its dependencies late, so uv says if one is missing.
        # Without --no-config, the project in the current folder can make it fail.
        check = (self.uv, "pip", "check", "--no-config", "--python", sys.executable)
        complete = _run(*check, env=self._folders()) == 0
        return probe.stdout.strip() if complete else None

    def _folders(self) -> dict[str, str]:
        """The folders of this copy; the shell may name others now."""
        folders = {"UV_TOOL_DIR": str(Path(sys.prefix).parent)}
        if self.launchers:
            folders["UV_TOOL_BIN_DIR"] = str(self.launchers[0].parent)
        return {**os.environ, **folders}

    def upgrade(self) -> int:
        _refuse_a_copy_in_use()
        try:
            return _run(self.uv, "tool", "upgrade", "musectl", env=self._folders())
        finally:
            self._put_launchers_back()

    def _put_launchers_back(self) -> None:
        # On Windows uv removes both launchers, stops at the one that is running and
        # leaves the other one missing. Its own copies stay beside the interpreter.
        for launcher in self.launchers:
            copy = Path(sys.executable).parent / launcher.name
            if launcher.exists() or not copy.exists():
                continue
            try:
                shutil.copy2(copy, launcher)
            except OSError as failure:
                raise update_failed(
                    f"{launcher} could not be put back: {failure.strerror}."
                ) from None

    def download_browser(self) -> bool:
        # A build that is already present is kept.
        return (
            _run(
                sys.executable,
                _NO_CURRENT_FOLDER,
                "-m",
                "playwright",
                "install",
                "chromium",
                env=self._folders(),
            )
            == 0
        )


def uv_installation() -> UvInstallation:
    """The running copy, refused unless ``uv`` installed it from PyPI."""
    # PEP 610: direct_url.json marks a checkout, a wheel file or a Git install.
    receipt = Path(sys.prefix) / "uv-receipt.toml"
    if (
        not receipt.is_file()
        or distribution("musectl").read_text("direct_url.json") is not None
    ):
        raise invalid_input(
            "This copy of musectl was not installed from PyPI with `uv tool install`; "
            "update it the way it was installed."
        )
    # Windows looks in the current folder first, where anyone may have put a uv.cmd.
    os.environ["NODEFAULTCURRENTDIRECTORYINEXEPATH"] = "1"
    uv = shutil.which("uv")
    if uv is None:
        raise invalid_input("`uv` installed this copy of musectl but is not on PATH.")
    tool = tomllib.loads(receipt.read_text(encoding="utf-8"))["tool"]
    return UvInstallation(
        uv,
        tuple(Path(c["install-path"]) for c in tool["entrypoints"]),
        _unpin(tool["requirements"]),
    )
