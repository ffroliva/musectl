"""Tests for pure local telemetry domain rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest

from musectl.domain.telemetry import (
    RETENTION_WEEKS,
    TelemetryEvent,
    crash_key,
    duration_bucket,
    env_disabled_reason,
    event_counters,
    exit_key,
    iso_week,
    retention_cutoff,
)


def test_iso_week_formats_utc_calendar_week() -> None:
    assert iso_week(datetime(2026, 12, 14, 12, 0, tzinfo=UTC)) == "2026-W51"
    # 2025-12-29 belongs to ISO week 2026-W01.
    assert iso_week(datetime(2025, 12, 29, 0, 0, tzinfo=UTC)) == "2026-W01"
    # Naive datetimes are treated as UTC.
    assert iso_week(datetime(2026, 1, 5, 8, 30)) == "2026-W02"


def test_retention_cutoff_keeps_exactly_53_iso_weeks() -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    cutoff = retention_cutoff(now)
    assert RETENTION_WEEKS == 53
    assert iso_week(now - timedelta(weeks=52)) == cutoff
    assert iso_week(now - timedelta(weeks=53)) < cutoff
    # Across a 53-week ISO year (2026 has 53 ISO weeks).
    jan_2027 = datetime(2027, 1, 4, 12, 0, tzinfo=UTC)  # 2027-W01
    assert retention_cutoff(jan_2027) == "2026-W02"
    assert retention_cutoff(jan_2027) > "2026-W01"


@pytest.mark.parametrize(
    ("seconds", "bucket"),
    [
        (-1.0, "<10s"),
        (0.0, "<10s"),
        (9.999, "<10s"),
        (10.0, "<1m"),
        (59.999, "<1m"),
        (60.0, "<5m"),
        (299.999, "<5m"),
        (300.0, "5m+"),
        (1200.0, "5m+"),
    ],
)
def test_duration_bucket_boundaries(seconds: float, bucket: str) -> None:
    assert duration_bucket(seconds) == bucket


def test_exit_key_formats_code_and_slug() -> None:
    assert exit_key(0, None) == "0:ok"
    assert exit_key(0, "") == "0:ok"
    assert exit_key(3, "not-logged-in") == "3:not-logged-in"
    assert exit_key(130, "interrupted") == "130:interrupted"


def test_crash_key_uses_external_outside_musectl_and_never_includes_message() -> None:
    payload = "https://muse.ai/c/private-id /private/path arg=value"
    try:
        raise RuntimeError(payload)
    except RuntimeError as exc:
        key = crash_key(exc)
    assert key == "RuntimeError:<external>"
    assert "private" not in key
    assert "/private" not in key


def test_crash_key_without_traceback_is_external() -> None:
    assert crash_key(ValueError("sensitive")) == "ValueError:<external>"


def test_crash_key_uses_innermost_musectl_function_name() -> None:
    # Calling iso_week with a non-datetime raises AttributeError inside musectl.domain.telemetry.
    cast_arg = cast(Any, "https://muse.ai/c/private-id")
    with pytest.raises(AttributeError) as exc_info:
        iso_week(cast_arg)
    key = crash_key(exc_info.value)
    assert key == "AttributeError:iso_week"
    assert "private" not in key


@pytest.mark.parametrize(
    ("telemetry_env", "dnt_env", "expected"),
    [
        (None, None, None),
        ("", "", None),
        ("1", "0", None),
        ("true", None, None),
        ("on", "0", None),
        ("0", None, "MUSECTL_TELEMETRY"),
        ("false", None, "MUSECTL_TELEMETRY"),
        ("FALSE", None, "MUSECTL_TELEMETRY"),
        ("off", None, "MUSECTL_TELEMETRY"),
        ("no", None, "MUSECTL_TELEMETRY"),
        (" 0 ", None, "MUSECTL_TELEMETRY"),
        (None, "1", "DO_NOT_TRACK"),
        (None, "true", "DO_NOT_TRACK"),
        ("1", "1", "DO_NOT_TRACK"),
        ("0", "1", "MUSECTL_TELEMETRY"),
    ],
)
def test_env_disabled_reason(
    telemetry_env: str | None,
    dnt_env: str | None,
    expected: str | None,
) -> None:
    assert env_disabled_reason(telemetry_env, dnt_env) == expected


def test_event_counters_include_only_populated_optional_metrics() -> None:
    minimal = TelemetryEvent(
        command="history list",
        flags=("--json", "--limit", "--json"),
        exit_code=0,
        problem_slug=None,
        duration_seconds=0.4,
        surface="cli",
    )
    assert event_counters(minimal) == [
        ("command", "history list"),
        ("flag", "--json"),
        ("flag", "--limit"),
        ("exit", "0:ok"),
        ("duration", "<10s"),
        ("surface", "cli"),
    ]

    full = TelemetryEvent(
        command="voice tts",
        flags=("--voice",),
        exit_code=1,
        problem_slug="unexpected",
        duration_seconds=310.0,
        surface="mcp",
        transport="noise",
        fallback=True,
        crash="RuntimeError:_run",
    )
    assert event_counters(full) == [
        ("command", "voice tts"),
        ("flag", "--voice"),
        ("exit", "1:unexpected"),
        ("duration", "5m+"),
        ("surface", "mcp"),
        ("transport", "noise"),
        ("fallback", "used"),
        ("crash", "RuntimeError:_run"),
    ]
