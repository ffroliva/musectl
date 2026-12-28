"""An installation made with ``uv tool install musectl``."""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from importlib.metadata import distribution
from pathlib import Path

from musectl.domain.problem import invalid_input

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

    def working_version(self) -> str | None:
        probe = subprocess.run(  # noqa: S603 - fixed arguments
            (sys.executable, "-c", _PROBE), capture_output=True, text=True, check=False
        )
        return probe.stdout.strip() if probe.returncode == 0 else None

    def upgrade(self) -> int:
        return _run(self.uv, "tool", "upgrade", "musectl")

    def download_browser(self) -> bool:
        # A build that is already present is kept.
        return _run(sys.executable, "-m", "playwright", "install", "chromium") == 0


def uv_installation() -> UvInstallation:
    """The running copy, refused unless ``uv`` installed it from PyPI."""
    # PEP 610: direct_url.json marks a checkout, a wheel file or a Git install.
    if (
        not (Path(sys.prefix) / "uv-receipt.toml").is_file()
        or distribution("musectl").read_text("direct_url.json") is not None
    ):
        raise invalid_input(
            "This copy of musectl was not installed from PyPI with `uv tool install`; "
            "update it the way it was installed."
        )
    uv = shutil.which("uv")
    if uv is None:
        raise invalid_input("`uv` installed this copy of musectl but is not on PATH.")
    return UvInstallation(uv)
