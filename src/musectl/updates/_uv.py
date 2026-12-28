"""An installation made with ``uv tool install musectl``."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from importlib.metadata import distribution
from pathlib import Path

from musectl.domain.problem import invalid_input

# A playwright.py or json.py in the current folder must not run in place of ours.
_NO_CURRENT_FOLDER = "-P"
# Imports the command line too: an upgrade cut short leaves readable metadata and
# modules that do not import.
_PROBE = (
    "import musectl.cli; from importlib.metadata import version; "
    "print(version('musectl'))"
)


def _run(*command: str) -> int:
    # Progress goes to stderr; stdout is kept for the result.
    return subprocess.run(  # noqa: S603 - fixed arguments
        command, stdin=subprocess.DEVNULL, stdout=sys.stderr, check=False
    ).returncode


@dataclass(frozen=True)
class UvInstallation:
    uv: str
    launchers: tuple[Path, ...]

    def working_version(self) -> str | None:
        probe = subprocess.run(  # noqa: S603 - fixed arguments
            (sys.executable, _NO_CURRENT_FOLDER, "-c", _PROBE),
            stdout=subprocess.PIPE,  # the reason for a failure stays on stderr
            text=True,
            check=False,
        )
        return probe.stdout.strip() if probe.returncode == 0 else None

    def upgrade(self) -> int:
        exit_code = _run(self.uv, "tool", "upgrade", "musectl")
        # On Windows uv removes both launchers, stops at the one that is running and
        # leaves the other one missing. Its own copies stay beside the interpreter.
        for launcher in self.launchers:
            copy = Path(sys.executable).parent / launcher.name
            if not launcher.exists() and copy.exists():
                launcher.unlink(missing_ok=True)  # a link whose target is gone
                shutil.copy2(copy, launcher)
        return exit_code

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
    uv = shutil.which("uv")
    if uv is None:
        raise invalid_input("`uv` installed this copy of musectl but is not on PATH.")
    commands = tomllib.loads(receipt.read_text(encoding="utf-8"))["tool"]["entrypoints"]
    return UvInstallation(uv, tuple(Path(c["install-path"]) for c in commands))
