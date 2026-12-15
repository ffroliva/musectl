"""Pure rules for the weekly telemetry report: body, platform labels and consent zones."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

REPORT_SCHEMA = 1
MAX_COUNT = 1_000_000

# Local counter metric -> report field, as fixed by the endpoint contract.
METRIC_FIELDS: dict[str, str] = {
    "command": "commands",
    "flag": "flags",
    "exit": "exits",
    "duration": "durations",
    "surface": "surfaces",
    "transport": "transports",
    "fallback": "fallbacks",
    "crash": "crashes",
}

_ARCHES: dict[str, str] = {
    "amd64": "x86_64",
    "x86_64": "x86_64",
    "arm64": "arm64",
    "aarch64": "arm64",
}

# IANA zones in EU/EEA countries and territories.
_EU_EEA_ZONES = frozenset(
    {
        "Africa/Ceuta",
        "America/Cayenne",
        "America/Guadeloupe",
        "America/Martinique",
        "America/Marigot",
        "America/St_Barthelemy",
        "Arctic/Longyearbyen",
        "Asia/Famagusta",
        "Asia/Nicosia",
        "Atlantic/Jan_Mayen",
        "Atlantic/Azores",
        "Atlantic/Canary",
        "Atlantic/Madeira",
        "Atlantic/Reykjavik",
        "Europe/Amsterdam",
        "Europe/Athens",
        "Europe/Berlin",
        "Europe/Bratislava",
        "Europe/Brussels",
        "Europe/Bucharest",
        "Europe/Budapest",
        "Europe/Busingen",
        "Europe/Copenhagen",
        "Europe/Dublin",
        "Europe/Helsinki",
        "Europe/Lisbon",
        "Europe/Ljubljana",
        "Europe/Luxembourg",
        "Europe/Madrid",
        "Europe/Malta",
        "Europe/Mariehamn",
        "Europe/Nicosia",
        "Europe/Oslo",
        "Europe/Paris",
        "Europe/Prague",
        "Europe/Riga",
        "Europe/Rome",
        "Europe/Sofia",
        "Europe/Stockholm",
        "Europe/Tallinn",
        "Europe/Vaduz",
        "Europe/Vienna",
        "Europe/Vilnius",
        "Europe/Warsaw",
        "Europe/Zagreb",
        "Indian/Reunion",
        "Indian/Mayotte",
        # Windows zone keys; over-inclusive: a key spanning any EU/EEA country counts.
        "Azores Standard Time",
        "Central Europe Standard Time",
        "Central European Standard Time",
        "E. Africa Standard Time",
        "E. Europe Standard Time",
        "FLE Standard Time",
        "GMT Standard Time",
        "Greenwich Standard Time",
        "GTB Standard Time",
        "Mauritius Standard Time",
        "Romance Standard Time",
        "SA Eastern Standard Time",
        "SA Western Standard Time",
        "W. Europe Standard Time",
    }
)

# IANA ``Area/City`` names; ``Etc/`` zones, bare abbreviations and POSIX rules are not.
_AREA_CITY = re.compile(r"(?!Etc/)[a-z_]+(/[a-z0-9_+-]+)+", re.IGNORECASE)
_EU_EEA_FOLDED = frozenset(zone.casefold() for zone in _EU_EEA_ZONES)
_WINDOWS_SUFFIX = " standard time"
_ZONEINFO = "zoneinfo/"


@dataclass(frozen=True)
class Platform:
    """Coarse facts about the installation that ride along with each report."""

    version: str
    python: str
    os: str
    arch: str


def report_body(
    week: str,
    counters: Mapping[str, Mapping[str, int]],
    *,
    report_id: str,
    platform: Platform,
) -> dict[str, object]:
    """Build the exact JSON body sent for ``week`` from its local counters."""
    body: dict[str, object] = {
        "schema": REPORT_SCHEMA,
        "report_id": report_id,
        "week": week,
        "version": platform.version,
        "python": platform.python,
        "os": platform.os,
        "arch": platform.arch,
    }
    for metric, field in METRIC_FIELDS.items():
        entries = {
            key: min(count, MAX_COUNT)
            for key, count in counters.get(metric, {}).items()
            if count >= 1
        }
        if entries:
            body[field] = entries
    return body


def os_name(sys_platform: str) -> str:
    """Map ``sys.platform`` to ``windows``, ``linux``, ``darwin`` or ``other``."""
    if sys_platform == "win32":
        return "windows"
    if sys_platform.startswith("linux"):
        return "linux"
    return "darwin" if sys_platform == "darwin" else "other"


def arch_name(machine: str) -> str:
    """Map ``platform.machine()`` to ``x86_64``, ``arm64`` or ``other``."""
    return _ARCHES.get(machine.lower(), "other")


def _zone_key(zone: str) -> str:
    """``zone`` without a leading ``:``, a path up to ``zoneinfo/``, or ``posix/``/``right/``."""
    name = zone.strip().removeprefix(":")
    folded = name.casefold()
    if _ZONEINFO in folded:
        name = name[folded.index(_ZONEINFO) + len(_ZONEINFO) :]
    for prefix in ("posix/", "right/"):
        if name.casefold().startswith(prefix):
            name = name[len(prefix) :]
    return name


def consent_required(zone: str | None, known_zones: frozenset[str]) -> bool:
    """Whether uploads need explicit consent: an EU/EEA zone, or a zone that is unknown.

    ``known_zones`` holds the IANA names the system knows (``zoneinfo.available_timezones``);
    an ``Area/City`` name outside it, compared case-insensitively, is unknown.
    """
    if zone is None:
        return True
    key = _zone_key(zone).casefold()
    if key in _EU_EEA_FOLDED:
        return True
    if key.endswith(_WINDOWS_SUFFIX):
        return False
    known = {name.casefold() for name in known_zones}
    return not (_AREA_CITY.fullmatch(key) and key in known)


def week_start(week: str) -> datetime:
    """Monday 00:00 UTC of the ISO week ``YYYY-Www``."""
    year, number = week.split("-W", 1)
    return datetime.fromisocalendar(int(year), int(number), 1).replace(tzinfo=UTC)
