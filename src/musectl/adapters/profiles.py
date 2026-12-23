"""Profile folders in the musectl home, and the move of a single-account home into one."""

from __future__ import annotations

import os
import re
from contextlib import suppress
from pathlib import Path

from musectl.domain.problem import MuseProblem, invalid_input
from musectl.domain.profile import DEFAULT_PROFILE, check_name, is_fingerprint

_PREFIX = "profile_"
SESSION = "session.json"
_ACCOUNT = "account"  # the fingerprint of the Muse account signed in here
_DATABASES = ("cache.db", "history.db")  # voices.json, .env and telemetry stay shared
_LOGS = ("-wal", "-shm", "-journal")
# Browser profiles of a sign-in, from this and earlier releases; a profile's own store removes them.
_LEFTOVER = re.compile(
    r"musectl-profile-.+|profile-[a-z0-9_]{8}|profile|session-.+\.tmp"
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


def read_account(folder: Path) -> str | None:
    """The account fingerprint saved in a profile folder; ``None`` if there is none."""
    try:
        text = (folder / _ACCOUNT).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if is_fingerprint(text) else None


def write_account(folder: Path, fingerprint: str | None) -> None:
    """Save the fingerprint of the account just signed in, or forget the old one."""
    path = folder / _ACCOUNT
    if fingerprint is None:
        path.unlink(missing_ok=True)
        return
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(fingerprint, encoding="utf-8")


def _to_move(home: Path, target: Path) -> list[str]:
    """The names to move, the session last; a database moves only with its logs.

    Its logs go first: while the database is still in the home, a stopped move goes on.
    """
    names = [
        f"{db}{log}"
        for db in _DATABASES
        if (home / db).is_file() and not (target / db).exists()
        for log in (*_LOGS, "")
        if (home / f"{db}{log}").exists()
    ]
    for path in sorted(home.iterdir()) if home.is_dir() else ():
        browser = path.is_file() or (path / "Default").is_dir()
        if (
            _LEFTOVER.fullmatch(path.name)
            and browser
            and not (target / path.name).exists()
        ):
            names.append(path.name)
    if (home / SESSION).is_file() and not (target / SESSION).exists():
        names.append(SESSION)
    return names


def migrate_single_account(home: Path) -> bool:
    """Move the account files of a home made before profiles into the ``default`` profile.

    The session moves last, so a move stopped half way is finished by the next call; a file
    another process moved first counts as moved. Returns whether anything moved.
    """
    target = profile_dir(home, DEFAULT_PROFILE)
    names = _to_move(home, target)
    if not names or any(n != DEFAULT_PROFILE for n in list_profiles(home)):
        return False
    target.mkdir(mode=0o700, exist_ok=True)
    try:
        for name in names:
            with suppress(FileNotFoundError):
                os.replace(home / name, target / name)
    except OSError:
        raise invalid_input.not_sent(
            "the saved session could not be moved into the default profile; "
            "close other musectl processes, such as an MCP server, and run the command again"
        ) from None
    return True
