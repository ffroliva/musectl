"""Pure rules for the weekly telemetry report: body, platform labels and week bounds."""

from __future__ import annotations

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


def week_start(week: str) -> datetime:
    """Monday 00:00 UTC of the ISO week ``YYYY-Www``."""
    year, number = week.split("-W", 1)
    return datetime.fromisocalendar(int(year), int(number), 1).replace(tzinfo=UTC)
