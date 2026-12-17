"""Profiles: one Muse account each, kept side by side in one musectl home."""

from __future__ import annotations

import re
from collections.abc import Sequence

from musectl.domain.problem import invalid_input

DEFAULT_PROFILE = "default"
_NAME = re.compile(r"[A-Za-z0-9_-]{1,128}")


def check_name(name: str) -> str:
    """The name itself, or ``invalid-input`` when it cannot name a profile folder."""
    if not _NAME.fullmatch(name):
        raise invalid_input("a profile name is 1 to 128 letters, digits, '_' or '-'")
    return name


def choose_profile(chosen: str | None, existing: Sequence[str]) -> str:
    """The profile a command uses: the one chosen, else the only one, else ``default``."""
    if chosen is not None:
        return check_name(chosen)
    if len(existing) == 1:
        return existing[0]
    if not existing:
        return DEFAULT_PROFILE
    raise invalid_input(
        f"several profiles and none chosen: {', '.join(sorted(existing))}; "
        "pick one with --profile NAME or `musectl auth use NAME`"
    )
