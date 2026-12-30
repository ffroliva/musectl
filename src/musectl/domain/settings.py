"""The settings musectl reads from the environment and `.env` files; one row per key."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Literal

from musectl.domain.guards import (
    max_generations_invalid_reason,
    no_spend_invalid_reason,
    parse_no_spend,
)
from musectl.domain.problem import invalid_input

# file: read from `.env` files; home: only the environment or a named env file may set it;
# env-only: no effect from a file; telemetry: stored by `musectl telemetry on|off`.
Kind = Literal["file", "home", "env-only", "telemetry"]
# Where a value comes from, highest precedence first.
Origin = Literal["env", "./.env", "env-file", "<home>/.env", "telemetry", "default"]


@dataclass(frozen=True)
class Setting:
    key: str
    kind: Kind
    allowed: tuple[str, ...] = ()
    default: str | None = None


SETTINGS: dict[str, Setting] = {
    s.key: s
    for s in (
        Setting("MUSECTL_TRANSPORT", "file", ("auto", "noise", "browser"), "auto"),
        Setting("MUSECTL_HISTORY", "file", ("off", "redacted", "store"), "store"),
        Setting("MUSECTL_HOME", "home"),
        Setting("MUSECTL_PROFILE", "file"),
        Setting("MUSECTL_MAX_GENERATIONS", "file"),
        Setting("MUSECTL_NO_SPEND", "file"),
        Setting("MUSECTL_TELEMETRY", "telemetry", default="on"),
        Setting("MUSECTL_MCP_SPEND", "env-only"),
    )
}


# What a person sets to limit musectl; the .env of a working folder may only tighten it.
_LIMITS = frozenset({"MUSECTL_NO_SPEND", "MUSECTL_MAX_GENERATIONS", "MUSECTL_HISTORY"})


def lookup(name: str) -> Setting | None:
    return SETTINGS.get(name.upper())


def suggest(name: str) -> str | None:
    """The key ``name`` most likely means, or ``None``."""
    upper = name.upper()
    if f"MUSECTL_{upper}" in SETTINGS:
        return f"MUSECTL_{upper}"
    close = difflib.get_close_matches(upper, SETTINGS, n=1, cutoff=0.7)
    return close[0] if close else None


def invalid_reason(setting: Setting, value: str) -> str | None:
    """Why ``value`` is not valid for ``setting``, or ``None``."""
    if setting.allowed and value not in setting.allowed:
        return f"must be one of {', '.join(setting.allowed)}"
    if setting.kind == "home" and not value.strip():
        return "must be a folder path"
    if setting.key == "MUSECTL_MAX_GENERATIONS":
        return max_generations_invalid_reason(value)
    if setting.key == "MUSECTL_NO_SPEND":
        return no_spend_invalid_reason(value)
    return None


def loosens(setting: Setting, mine: str, theirs: str) -> bool:
    """Whether ``theirs`` lifts a limit that ``mine`` sets, or moves to another account.

    An invalid ``mine`` counts as a limit.
    """
    if setting.key == "MUSECTL_PROFILE":
        return mine != theirs
    if setting.key not in _LIMITS or invalid_reason(setting, theirs) is not None:
        return False
    if invalid_reason(setting, mine) is not None:
        return True
    if setting.key == "MUSECTL_NO_SPEND":
        return parse_no_spend(mine) and not parse_no_spend(theirs)
    if setting.key == "MUSECTL_MAX_GENERATIONS":
        return int(mine) < int(theirs)
    strictest_first = setting.allowed
    return strictest_first.index(mine) < strictest_first.index(theirs)


def check_value(setting: Setting, value: str) -> None:
    reason = invalid_reason(setting, value)
    if reason is not None:
        raise invalid_input(f"invalid value for {setting.key}: {reason}, not {value!r}")


def check_key(name: str) -> Setting:
    """The setting called ``name``, or a refusal with a hint."""
    setting = lookup(name)
    if setting is None:
        hint = suggest(name)
        tail = f"; did you mean {hint}?" if hint else ""
        raise invalid_input(f"unknown key {name.upper()}{tail}")
    return setting


def check_settable(name: str, *, local: bool) -> Setting:
    """The setting ``config set`` may write to the chosen file, or a refusal."""
    setting = check_key(name)
    if setting.kind == "telemetry":
        raise invalid_input(f"{setting.key} is managed by `musectl telemetry on|off`")
    if setting.kind == "env-only":
        raise invalid_input(
            f"{setting.key} has no effect from a .env file: set it in the environment"
        )
    if setting.kind == "home" and not local:
        raise invalid_input(
            f"{setting.key} locates <home>/.env, so that file cannot set it: "
            "set it in the environment, or in a file of your own with --local --env-file FILE"
        )
    return setting


@dataclass(frozen=True)
class Entry:
    """One key as musectl sees it: what is stored (*value*) and what applies (*effective*)."""

    key: str
    value: str | None
    origin: Origin
    path: str | None
    note: str | None = None
    effective: str | None = None

    @property
    def state(self) -> Literal["set", "unset"]:
        return "unset" if self.origin == "default" else "set"
