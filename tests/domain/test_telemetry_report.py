"""Unit tests for the weekly report body and the upload rules in the domain."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from musectl.domain.telemetry_report import (
    Platform,
    arch_name,
    consent_required,
    os_name,
    report_body,
    week_start,
)

_PLATFORM = Platform(version="0.3.0", python="3.13", os="windows", arch="x86_64")


def test_report_body_maps_every_metric_to_its_contract_field() -> None:
    counters = {
        "command": {"chat list": 3},
        "flag": {"--json": 2},
        "exit": {"0:ok": 3},
        "duration": {"<10s": 3},
        "surface": {"cli": 3},
        "transport": {"noise": 2},
        "fallback": {"used": 1},
        "crash": {"KeyError:run": 1},
    }

    body = report_body("2026-W50", counters, report_id="r-1", platform=_PLATFORM)

    assert body == {
        "schema": 1,
        "report_id": "r-1",
        "week": "2026-W50",
        "version": "0.3.0",
        "python": "3.13",
        "os": "windows",
        "arch": "x86_64",
        "commands": {"chat list": 3},
        "flags": {"--json": 2},
        "exits": {"0:ok": 3},
        "durations": {"<10s": 3},
        "surfaces": {"cli": 3},
        "transports": {"noise": 2},
        "fallbacks": {"used": 1},
        "crashes": {"KeyError:run": 1},
    }


def test_report_body_omits_empty_and_unknown_maps_and_bounds_counts() -> None:
    counters = {
        "command": {"credits": 2_000_000, "chat list": 0},
        "flag": {},
        "unknown": {"x": 1},
    }

    body = report_body("2026-W50", counters, report_id="r", platform=_PLATFORM)

    assert body["commands"] == {"credits": 1_000_000}
    assert "flags" not in body
    assert "unknown" not in body


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("win32", "windows"),
        ("linux", "linux"),
        ("darwin", "darwin"),
        ("freebsd14", "other"),
    ],
)
def test_os_name(platform: str, expected: str) -> None:
    assert os_name(platform) == expected


@pytest.mark.parametrize(
    ("machine", "expected"),
    [
        ("AMD64", "x86_64"),
        ("x86_64", "x86_64"),
        ("arm64", "arm64"),
        ("aarch64", "arm64"),
        ("ARM64", "arm64"),
        ("riscv64", "other"),
    ],
)
def test_arch_name(machine: str, expected: str) -> None:
    assert arch_name(machine) == expected


# A stand-in for zoneinfo.available_timezones(), which is empty without tzdata.
KNOWN_ZONES = frozenset(
    {
        "America/New_York",
        "America/Argentina/Buenos_Aires",
        "Asia/Tokyo",
        "Atlantic/Jan_Mayen",
        "CET",
        "EST5EDT",
        "Etc/GMT+1",
        "Etc/UTC",
        "Europe/Berlin",
        "Europe/Nicosia",
        "Europe/Paris",
        "UTC",
    }
)


@pytest.mark.parametrize(
    ("zone", "expected"),
    [
        ("Europe/Berlin", True),
        ("W. Europe Standard Time", True),
        ("GMT Standard Time", True),
        (None, True),
        ("America/New_York", False),
        ("Asia/Tokyo", False),
        ("America/Argentina/Buenos_Aires", False),
        ("Tokyo Standard Time", False),
        (":Europe/Berlin", True),
        (":America/New_York", False),
        ("Europe/Nicosia", True),
        ("Atlantic/Jan_Mayen", True),
        ("Mauritius Standard Time", True),
        ("SA Western Standard Time", True),
        ("SA Eastern Standard Time", True),
        ("E. Africa Standard Time", True),
        ("UTC", True),
        ("Etc/UTC", True),
        ("Etc/GMT+1", True),
        ("CET-1CEST,M3.5.0,M10.5.0/3", True),
        ("EST5EDT", True),
        ("", True),
        # Spellings that name an EU/EEA zone in another form.
        ("posix/Europe/Paris", True),
        ("right/Europe/Berlin", True),
        (":posix/Europe/Paris", True),
        ("/usr/share/zoneinfo/right/Europe/Paris", True),
        ("europe/paris", True),
        ("EUROPE/BERLIN", True),
        ("w. europe standard time", True),
        ("posix/America/New_York", False),
        ("america/new_york", False),
        ("etc/utc", True),
        # Area/City in form only: not a zone the system knows.
        ("Mars/Olympus_Mons", True),
        ("America/Nowhere", True),
    ],
)
def test_consent_required_for_eu_eea_or_unknown_zones(
    zone: str | None, expected: bool
) -> None:
    assert consent_required(zone, KNOWN_ZONES) is expected


def test_without_a_zone_database_every_iana_name_is_unknown() -> None:
    assert consent_required("America/New_York", frozenset())
    assert not consent_required("Tokyo Standard Time", frozenset())


def test_week_start_is_monday_midnight_utc() -> None:
    assert week_start("2026-W50") == datetime(2026, 12, 7, tzinfo=UTC)
