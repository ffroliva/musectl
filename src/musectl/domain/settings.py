"""The settings a user can fix once in the config file; one row per key."""

from __future__ import annotations

from dataclasses import dataclass

from musectl.domain.problem import invalid_input


@dataclass(frozen=True)
class Setting:
    allowed: tuple[str, ...]
    env: str
    default: str


SETTINGS: dict[str, Setting] = {
    "transport": Setting(("auto", "noise", "browser"), "MUSECTL_TRANSPORT", "auto"),
    "history": Setting(("off", "redacted", "store"), "MUSECTL_HISTORY", "store"),
}


def check(key: str, value: object) -> None:
    """Raise ``invalid_input`` unless ``key`` is a setting and ``value`` is allowed."""
    setting = SETTINGS.get(key)
    if setting is None:
        raise invalid_input(
            f"unknown setting {key!r}; the settings are {', '.join(SETTINGS)}"
        )
    if value not in setting.allowed:
        raise invalid_input(
            f"{key} must be one of {', '.join(setting.allowed)}, not {value!r}"
        )
