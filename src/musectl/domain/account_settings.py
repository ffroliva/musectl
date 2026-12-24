"""The Muse account's settings, mapped from what the Settings dialog shows (OKF-012).

Only the English page has been observed. A value that is missing or has another
shape is ``None`` and named in ``unread``; nothing is guessed. The mode (light, dark) is
left out: each browser keeps its own.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Any

from musectl.domain.problem import invalid_input, page_changed

# Section of the dialog -> the values it holds that can be read.
SECTIONS = {
    "General": ("theme",),
    "Browser": ("browser",),
    "Permissions": ("connectors_permission", "web_access_permission"),
    "Data controls": ("improve_models",),
    "Voice and avatar": ("voice", "live_avatar"),
}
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
_LABELS = {
    "live_avatar": _AVATAR,
    "connectors_permission": "Connector defaults",
    "web_access_permission": "Web access defaults",
    "browser.upload_files": _BROWSER["upload_files"],
}
_CUSTOM = "Custom, "  # how the page marks a browser permission that was set once
_SWITCH = {"on": True, "off": False}
# Setting -> the values it can be changed to; only changes tried on muse.ai (OKF-012).
CHANGEABLE: Mapping[str, tuple[str, ...]] = {
    "theme": _THEMES,
    "live_avatar": tuple(_SWITCH),
    "connectors_permission": _PERMISSIONS,
    "web_access_permission": _PERMISSIONS,
    "browser.upload_files": ("Ask", "Deny"),
}
# ``voice`` takes a name of Muse's catalog, which only the page can check.
SETTABLE = (*CHANGEABLE, "voice")
_LONGEST_VOICE = 100


@dataclass(frozen=True)
class AccountSettings:
    theme: str | None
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

    def value(self, name: str) -> str | bool | None:
        """The value of a setting in ``SETTABLE``, as a change names it."""
        group, _, key = name.partition(".")
        if not key:
            return getattr(self, name)
        shown = getattr(self, group)[key]
        return shown and shown.removeprefix(_CUSTOM)


@dataclass(frozen=True)
class SettingChange:
    name: str
    section: str  # the section of the dialog that holds the setting
    value: str | bool  # as ``AccountSettings`` holds it
    label: str  # the control's name on the page; for a permission, the heading above it


def parse_change(name: str, text: str) -> SettingChange:
    if name not in SETTABLE:
        raise invalid_input(f"the setting must be one of: {', '.join(SETTABLE)}")
    section = next(s for s, names in SECTIONS.items() if name.split(".")[0] in names)
    if name == "voice":
        voice = " ".join(text.split())  # as the page compares names
        if not text.strip().isprintable() or not 0 < len(voice) <= _LONGEST_VOICE:
            raise invalid_input("voice must be a name from `musectl voice list`")
        return SettingChange(name, section, voice, voice)
    choices = CHANGEABLE[name]
    chosen = next((c for c in choices if c.casefold() == text.casefold()), None)
    if chosen is None:
        raise invalid_input(f"{name} must be one of: {', '.join(choices)}")
    label = _LABELS.get(name, chosen)
    return SettingChange(name, section, _SWITCH.get(chosen, chosen), label)


def parse_account_settings(raw: Mapping[str, Mapping[str, Any]]) -> AccountSettings:
    """``raw`` holds, per section that could be read, what its controls show."""
    settings = _map(raw)
    if settings == _map({}):
        raise page_changed("no value of the Settings dialog could be read")
    return settings


def section_is_read(name: str, raw: Mapping[str, Any]) -> bool:
    """Whether ``raw`` gives every value that the section ``name`` holds."""
    unread = {value.partition(".")[0] for value in _map({name: raw}).unread}
    return unread.isdisjoint(SECTIONS[name])


def _map(raw: Mapping[str, Mapping[str, Any]]) -> AccountSettings:
    voice = raw.get("Voice and avatar", {})
    connectors, web = _permissions(raw.get("Permissions", {}).get("radios", []))
    return AccountSettings(
        theme=_only(raw.get("General", {}).get("checked", []), _THEMES),
        browser=_browser(raw.get("Browser", {}).get("buttons", [])),
        connectors_permission=connectors,
        web_access_permission=web,
        improve_models=_switch(
            raw.get("Data controls", {}).get("switches", []), _IMPROVE
        ),
        voice=_voice(voice.get("lines", [])),
        live_avatar=_switch(voice.get("switches", []), _AVATAR),
    )


def _only(chosen: list[str], names: tuple[str, ...]) -> str | None:
    known = [name for name in chosen if name in names]
    return known[0] if len(known) == 1 else None


def _browser(buttons: list[str]) -> dict[str, str | None]:
    values: dict[str, str | None] = {}
    for key, name in _BROWSER.items():
        prefix = f"{name}, "
        found = [b.removeprefix(prefix) for b in buttons if b.startswith(prefix)]
        values[key] = found[0] if len(found) == 1 else None
    return values


def _permissions(radios: list[list[Any]]) -> tuple[str | None, str | None]:
    """``radios`` holds the heading above each choice, its value and its state."""
    if len(radios) != 4:
        return None, None
    connectors, web = (
        _only([value for above, value, on in radios if on and above == h], _PERMISSIONS)
        for h in (_LABELS["connectors_permission"], _LABELS["web_access_permission"])
    )
    return connectors, web


def _switch(switches: list[list[str]], label: str) -> bool | None:
    if len(switches) != 1 or switches[0][0] != label:
        return None
    return {"true": True, "false": False}.get(switches[0][1])


def _voice(lines: list[str]) -> str | None:
    """The one line between the headings ``Voice`` and ``Live avatar``."""
    if "Voice" not in lines or "Live avatar" not in lines:
        return None
    between = lines[lines.index("Voice") + 1 : lines.index("Live avatar")]
    return between[0] if len(between) == 1 else None
