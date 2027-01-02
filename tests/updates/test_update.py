"""The update use case, against an installation held in memory."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from musectl.domain.problem import MuseProblem
from musectl.updates._update import Updated, update


@dataclass
class FakeInstallation:
    version: str | None = "0.5.0"
    newest: str | None = "0.6.0"
    exit_code: int = 0
    browser_downloads: bool = True
    unpin: str | None = None
    browser_for: list[str | None] = field(default_factory=list)

    def working_version(self) -> str | None:
        return self.version

    def upgrade(self) -> int:
        self.version = self.newest
        return self.exit_code

    def download_browser(self) -> bool:
        self.browser_for.append(self.version)
        return self.browser_downloads


def test_the_browser_is_downloaded_for_the_new_version() -> None:
    installation = FakeInstallation()

    done = update(installation)

    assert done == Updated("0.5.0", "0.6.0")
    assert done.changed
    assert installation.browser_for == ["0.6.0"]


def test_an_installation_without_a_newer_release_is_repaired() -> None:
    installation = FakeInstallation(newest="0.5.0")

    assert not update(installation).changed
    assert installation.browser_for == ["0.5.0"]


def test_a_pinned_copy_reports_the_command_that_frees_it() -> None:
    installation = FakeInstallation(newest="0.5.0", unpin="uv tool install it")

    assert update(installation) == Updated("0.5.0", "0.5.0", "uv tool install it")


def test_an_upgrade_counts_when_the_running_launcher_could_not_be_replaced() -> None:
    assert update(FakeInstallation(exit_code=1)).after == "0.6.0"


@pytest.mark.parametrize(
    ("installation", "slug", "detail"),
    [
        (
            FakeInstallation(newest="0.5.0", exit_code=7),
            "update-failed",
            "exited 7; musectl is still 0.5.0",
        ),
        (FakeInstallation(newest=None), "update-failed", "does not start"),
        (
            FakeInstallation(browser_downloads=False),
            "browser-unavailable",
            "is at 0.6.0",
        ),
    ],
)
def test_a_failure_names_what_happened(
    installation: FakeInstallation, slug: str, detail: str
) -> None:
    with pytest.raises(MuseProblem) as caught:
        update(installation)

    assert caught.value.problem.type.endswith(slug)
    assert detail in caught.value.problem.detail
    assert "playwright==" not in caught.value.problem.remediation


def test_an_interrupted_upgrade_says_how_to_repair_the_copy() -> None:
    class Interrupted(FakeInstallation):
        def upgrade(self) -> int:
            raise KeyboardInterrupt

    installation = Interrupted()
    with pytest.raises(MuseProblem) as caught:
        update(installation)

    assert caught.value.problem.type.endswith("update-failed")
    assert "--reinstall" in caught.value.problem.remediation
