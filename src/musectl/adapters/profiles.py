"""Profile folders in the musectl home, and the move of a single-account home into one."""

from __future__ import annotations

import os
from pathlib import Path

from musectl.domain.problem import MuseProblem, invalid_input
from musectl.domain.profile import DEFAULT_PROFILE, check_name

_PREFIX = "profile_"
SESSION = "session.json"
# What belongs to one account; voices.json, .env and telemetry stay shared.
_ACCOUNT_FILES = tuple(
    f"{db}{suffix}"
    for db in ("cache.db", "history.db")
    for suffix in ("", "-wal", "-shm", "-journal")
)


def profile_dir(home: Path, name: str) -> Path:
    return home / f"{_PREFIX}{name}"


def list_profiles(home: Path) -> list[str]:
    """The profile names in ``home``, sorted; a folder whose name cannot be a profile is skipped."""
    if not home.is_dir():
        return []
    names = []
    for path in home.glob(f"{_PREFIX}*"):
        name = path.name.removeprefix(_PREFIX)
        try:
            check_name(name)
        except MuseProblem:
            continue
        if path.is_dir():
            names.append(name)
    return sorted(names)


def signed_in(home: Path, name: str) -> bool:
    """Whether the profile holds a saved session; the file is not read."""
    return (profile_dir(home, name) / SESSION).is_file()


def migrate_single_account(home: Path) -> bool:
    """Move the account files of a home made before profiles into the ``default`` profile.

    The session moves last, so a move stopped half way is finished by the next call.
    A file the profile already has stays where it is. Returns whether anything moved.
    """
    target = profile_dir(home, DEFAULT_PROFILE)
    names = [
        n
        for n in (*_ACCOUNT_FILES, SESSION)
        if (home / n).is_file() and not (target / n).exists()
    ]
    if not names or any(n != DEFAULT_PROFILE for n in list_profiles(home)):
        return False
    target.mkdir(mode=0o700, exist_ok=True)
    try:
        for name in names:
            os.replace(home / name, target / name)
    except OSError:
        raise invalid_input.not_sent(
            "the saved session could not be moved into the default profile; "
            "close other musectl processes, such as an MCP server, and run the command again"
        ) from None
    return True
