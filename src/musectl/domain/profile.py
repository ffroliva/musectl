"""Profiles: one Muse account each, kept side by side in one musectl home."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence

from musectl.domain.problem import invalid_input

DEFAULT_PROFILE = "default"
_NAME = re.compile(r"[A-Za-z0-9_-]{1,128}")
_FINGERPRINT = re.compile(r"[0-9a-f]{16}")


def check_name(name: str) -> str:
    """The name itself, or ``invalid-input`` when it cannot name a profile folder."""
    if not _NAME.fullmatch(name):
        raise invalid_input("a profile name is 1 to 128 letters, digits, '_' or '-'")
    return name


def account_fingerprint(main_chat_id: str) -> str:
    """A short hash naming the Muse account by its main chat, without showing the id."""
    return hashlib.sha256(main_chat_id.encode("utf-8")).hexdigest()[:16]


def is_fingerprint(text: str) -> bool:
    """Whether ``text`` is a fingerprint, so it is safe as a file name."""
    return _FINGERPRINT.fullmatch(text) is not None


def same_account(name: str, accounts: Mapping[str, str | None]) -> list[str]:
    """The other profiles that hold the account of ``name``."""
    mine = accounts.get(name)
    if mine is None:
        return []
    return sorted(n for n, fp in accounts.items() if fp == mine and n != name)


def choose_profile(chosen: str | None, existing: Sequence[str]) -> str:
    """The profile a command uses: the one chosen, else the only one, else ``default``."""
    if chosen is not None:
        check_name(chosen)
        same = [n for n in existing if n.casefold() == chosen.casefold()]
        if same and chosen not in same:  # one folder on Windows and macOS
            raise invalid_input.not_sent(
                f"the profile {same[0]} exists; {chosen} differs from it only in case"
            )
        return chosen
    if len(existing) == 1:
        return existing[0]
    if not existing:
        return DEFAULT_PROFILE
    raise invalid_input(
        f"several profiles and none chosen: {', '.join(sorted(existing))}; "
        "pick one with --profile NAME or `musectl auth use NAME`"
    )
