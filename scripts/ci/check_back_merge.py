"""Fail while a final release tag is not part of the checked-out commit.

A pull request into ``develop`` is checked on its merge commit, so the pull request that
merges the release back passes and every other one waits for it.
"""

from __future__ import annotations

import re
import subprocess


def missing_releases() -> list[str]:
    """The final release tags that ``HEAD`` does not contain."""
    listed = subprocess.run(
        ["git", "tag", "--list", "v*", "--no-merged", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return [t for t in listed.stdout.split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]


if __name__ == "__main__":
    if tags := missing_releases():
        raise SystemExit(
            f"::error::{', '.join(tags)}: tagged but not merged back into develop. "
            "Follow RELEASE.md from step 11, or 'If the workflow fails before the PyPI "
            "upload' for a release that was not published. Then update this branch."
        )
