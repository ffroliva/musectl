"""Fail while the newest final release is not part of the checked-out commit.

A pull request into ``develop`` is checked on its merge commit, so the pull request that
merges the release back passes and every other one waits for it.
"""

from __future__ import annotations

import re
import subprocess


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=False)  # noqa: S603, S607


def missing_release() -> str | None:
    """The newest final release tag when ``HEAD`` does not contain it."""
    listed = _git("tag", "--list", "v*")
    listed.check_returncode()
    finals = [
        tag for tag in listed.stdout.split() if re.fullmatch(r"v\d+\.\d+\.\d+", tag)
    ]
    if not finals:
        return None
    newest = max(finals, key=lambda tag: tuple(map(int, tag[1:].split("."))))
    merged = _git("merge-base", "--is-ancestor", newest, "HEAD")
    if merged.returncode not in (0, 1):
        merged.check_returncode()
    return None if merged.returncode == 0 else newest


if __name__ == "__main__":
    if tag := missing_release():
        raise SystemExit(
            f"::error::{tag} is released but not merged back into develop. "
            "Finish steps 11 and 12 of RELEASE.md, then update this branch from develop."
        )
