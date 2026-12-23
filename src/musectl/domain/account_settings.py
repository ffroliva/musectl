"""The Muse account's settings, mapped from what the Settings dialog shows (OKF-012).

Only the English page has been observed. A value that is missing or has another
shape is ``None`` and named in ``unread``; nothing is guessed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Any

from musectl.domain.problem import page_changed

SECTIONS = (
    "General",
    "Browser",
    "Permissions",
    "Data controls",
    "Voice and avatar",
)
_THEMES = (
    "Match my avatar",
    "Default",
    "Blue",
    "Purple",
    "Pink",
    "Orange",
    "Green",
    "Beige",
    "Monochrome",
)
# Field name -> the name the Browser section shows.
_BROWSER = {
    "other_devices": "Use your browsers on your other devices",
    "visit_websites": "Visit websites",
    "saved_credentials": "Fill saved credentials",
    "download_files": "Download files",
    "upload_files": "Upload files",
    "background_sync": "Background sync",
}
_PERMISSIONS = ("auto_allow", "always_ask")
_IMPROVE = "Help improve our AI models"
_AVATAR = "Show the live avatar in voice calls"


@dataclass(frozen=True)
class AccountSettings:
    theme: str | None
    mode: str | None  # the page shows no mark of the chosen mode
    browser: Mapping[str, str | None]  # Muse's own wording, e.g. "Custom, Allow"
    connectors_permission: str | None
    web_access_permission: str | None
    improve_models: bool | None
    voice: str | None
    live_avatar: bool | None

    @property
    def unread(self) -> tuple[str, ...]:
        names: list[str] = []
        for field in fields(self):
            value = getattr(self, field.name)
            if field.name == "browser":
                names += [f"browser.{k}" for k, v in value.items() if v is None]
            elif value is None:
                names.append(field.name)
        return tuple(names)


def parse_account_settings(raw: Mapping[str, Mapping[str, Any]]) -> AccountSettings:
    """``raw`` holds, per section that could be read, what its controls show."""
    if not raw:
        raise page_changed("no section of the Settings dialog could be read")
    voice = raw.get("Voice and avatar", {})
    connectors, web = _permissions(raw.get("Permissions", {}).get("radios", []))
    return AccountSettings(
        theme=_theme(raw.get("General", {}).get("checked", [])),
        mode=None,
        browser=_browser(raw.get("Browser", {}).get("buttons", [])),
        connectors_permission=connectors,
        web_access_permission=web,
        improve_models=_switch(
            raw.get("Data controls", {}).get("switches", []), _IMPROVE
        ),
        voice=_voice(voice.get("lines", [])),
        live_avatar=_switch(voice.get("switches", []), _AVATAR),
    )


def _theme(checked: list[str]) -> str | None:
    known = [name for name in checked if name in _THEMES]
    return known[0] if len(known) == 1 else None


def _browser(buttons: list[str]) -> dict[str, str | None]:
    values: dict[str, str | None] = {}
    for key, name in _BROWSER.items():
        prefix = f"{name}, "
        found = [b.removeprefix(prefix) for b in buttons if b.startswith(prefix)]
        values[key] = found[0] if len(found) == 1 else None
    return values


def _permissions(radios: list[list[Any]]) -> tuple[str | None, str | None]:
    """The two pairs in page order; any other shape would make the order a guess."""
    pairs = [radios[:2], radios[2:]]
    if any(
        sorted(value for value, _ in pair) != sorted(_PERMISSIONS) for pair in pairs
    ):
        return None, None
    chosen = [[value for value, on in pair if on] for pair in pairs]
    first, second = (c[0] if len(c) == 1 else None for c in chosen)
    return first, second


def _switch(switches: list[list[str]], label: str) -> bool | None:
    if len(switches) != 1 or switches[0][0] != label:
        return None
    return {"true": True, "false": False}.get(switches[0][1])


def _voice(lines: list[str]) -> str | None:
    if "Voice" not in lines:
        return None
    after = lines[lines.index("Voice") + 1 :]
    return after[0] if after and after[0] != _AVATAR else None
