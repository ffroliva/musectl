"""The update use case and the port it needs."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from musectl.domain.problem import browser_unavailable, update_failed


@dataclass(frozen=True)
class Updated:
    before: str
    after: str
    unpin: str | None = None  # see Installation

    @property
    def changed(self) -> bool:
        return self.before != self.after


class Installation(Protocol):
    @property
    def unpin(self) -> str | None:
        """The command that installs the newest stable release over a copy held to a version."""
        ...

    def working_version(self) -> str | None:
        """The version a new process starts, or ``None`` when it does not start."""
        ...

    def upgrade(self) -> int:
        """Install the newest version; the exit code of the package manager."""
        ...

    def download_browser(self) -> bool:
        """Download the Chromium that the installed version needs."""
        ...


def _working_version(installation: Installation) -> str:
    version = installation.working_version()
    if version is None:
        raise update_failed("The installed musectl does not start.")
    return version


def update(installation: Installation) -> Updated:
    before = _working_version(installation)
    try:
        exit_code = installation.upgrade()
    except KeyboardInterrupt:
        raise update_failed("The upgrade was interrupted.") from None
    after = _working_version(installation)
    # On Windows uv installs the package, then exits non-zero because it cannot replace
    # the musectl.exe that is running this. That launcher starts the new version.
    if exit_code != 0 and after == before:
        raise update_failed(
            f"The upgrade exited {exit_code}; musectl is still {before}."
        )
    if not installation.download_browser():
        failure = browser_unavailable(
            f"musectl is at {after}, but its Chromium could not be downloaded."
        )
        # The usual advice names the Playwright version of the code from before.
        failure.problem = replace(
            failure.problem, remediation="Run `musectl update` again."
        )
        raise failure
    return Updated(before, after, installation.unpin)
