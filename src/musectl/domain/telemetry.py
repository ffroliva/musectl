"""Pure local telemetry rules: weekly buckets, counters and opt-out policy."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

RETENTION_WEEKS = 53

Surface = Literal["cli", "mcp"]
Transport = Literal["noise", "browser", "cache"]
DurationBucket = Literal["<10s", "<1m", "<5m", "5m+"]
StatusReason = Literal["enabled", "MUSECTL_TELEMETRY", "DO_NOT_TRACK", "sentinel"]

VALID_TRANSPORTS: frozenset[str] = frozenset({"noise", "browser", "cache"})
_DISABLED_VALUES: frozenset[str] = frozenset({"0", "false", "off", "no"})


@dataclass(frozen=True)
class TelemetryStatus:
    """Effective local telemetry state and the reason behind it."""

    enabled: bool
    reason: StatusReason


@dataclass(frozen=True)
class TelemetryEvent:
    """One completed CLI command or MCP tool invocation to count locally."""

    command: str
    flags: tuple[str, ...] = ()
    exit_code: int = 0
    problem_slug: str | None = None
    duration_seconds: float = 0.0
    surface: Surface = "cli"
    transport: Transport | None = None
    fallback: bool = False
    crash: str | None = None


def iso_week(moment: datetime) -> str:
    """Return the UTC ISO-8601 week key ``YYYY-Www`` for ``moment``."""
    utc = (
        moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    )
    iso = utc.isocalendar()
    return f"{iso.year:04d}-W{iso.week:02d}"


def retention_cutoff(moment: datetime, weeks: int = RETENTION_WEEKS) -> str:
    """Return the oldest ISO week key retained at ``moment``."""
    return iso_week(moment - timedelta(weeks=weeks - 1))


def duration_bucket(seconds: float) -> DurationBucket:
    """Bucket an elapsed duration into coarse ranges."""
    if seconds < 10.0:
        return "<10s"
    if seconds < 60.0:
        return "<1m"
    if seconds < 300.0:
        return "<5m"
    return "5m+"


def exit_key(exit_code: int, problem_slug: str | None) -> str:
    """Format the ``exit`` counter key as ``<exit code>:<slug or ok>``."""
    return f"{exit_code}:{problem_slug or 'ok'}"


def crash_key(exc: BaseException) -> str:
    """Format an unexpected exception class and innermost ``musectl.`` function name.

    Never includes exception messages, file paths, arguments or values.
    """
    tb = exc.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    location = "<external>"
    if tb is not None:
        module = tb.tb_frame.f_globals.get("__name__", "")
        if isinstance(module, str) and module.startswith("musectl."):
            location = tb.tb_frame.f_code.co_name
    return f"{type(exc).__name__}:{location}"


def env_disabled_reason(
    musectl_telemetry: str | None,
    do_not_track: str | None,
) -> Literal["MUSECTL_TELEMETRY", "DO_NOT_TRACK"] | None:
    """Return which environment variable disables telemetry, or None if neither does."""
    if (
        musectl_telemetry is not None
        and musectl_telemetry.strip().lower() in _DISABLED_VALUES
    ):
        return "MUSECTL_TELEMETRY"
    if do_not_track is not None:
        cleaned = do_not_track.strip()
        if cleaned and cleaned != "0":
            return "DO_NOT_TRACK"
    return None


def event_counters(event: TelemetryEvent) -> list[tuple[str, str]]:
    """Expand ``event`` into ``(metric, key)`` counter increments."""
    pairs: list[tuple[str, str]] = [("command", event.command)]
    for flag in sorted(set(event.flags)):
        pairs.append(("flag", flag))
    pairs.append(("exit", exit_key(event.exit_code, event.problem_slug)))
    pairs.append(("duration", duration_bucket(event.duration_seconds)))
    pairs.append(("surface", event.surface))
    if event.transport is not None and event.transport in VALID_TRANSPORTS:
        pairs.append(("transport", event.transport))
    if event.fallback:
        pairs.append(("fallback", "used"))
    if event.crash:
        pairs.append(("crash", event.crash))
    return pairs
