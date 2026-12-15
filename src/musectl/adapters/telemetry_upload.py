"""Weekly upload of local telemetry counters: notice, consent, due-week claim and sender.

Everything here is best-effort and fail-closed: when the state cannot be read, nothing is
sent, and no error reaches the command that triggered it. The network call runs in a
detached child process (``python -m musectl.adapters.telemetry_upload <week>``).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from contextlib import closing, suppress
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, TextIO
from uuid import uuid4

from musectl.adapters.session_store import default_home
from musectl.adapters.telemetry_sqlite import (
    COUNTERS_SCHEMA,
    SqliteTelemetry,
    telemetry_status,
)
from musectl.domain.telemetry import iso_week
from musectl.domain.telemetry_report import (
    Platform,
    arch_name,
    consent_required,
    os_name,
    report_body,
    week_start,
)

ENDPOINT = "https://musectl-telemetry.ffroliva.workers.dev/v1/report"
CONSENT_FILE = "telemetry.consent"
NOTICE_VERSION = 1
TIMEOUT_S = 5.0
REPORT_ID_PLACEHOLDER = "<assigned when sent>"
CONSENT_REASON = "consent needed in this region: run musectl telemetry on"
_DAY = timedelta(days=1)
_WEEK = timedelta(days=7)
_WEEK_PATTERN = re.compile(r"\d{4}-W\d{2}")
_RETRY_STATUSES = frozenset({408, 429})
_STOPPED_STATUS = 410
_MAX_WEEKS_BACK = 8  # the endpoint refuses older weeks
_LOCALTIME = "/etc/localtime"
_TIMEZONE_FILE = Path("/etc/timezone")

_NOTICE_COMMON = (
    "musectl can send weekly usage totals to help improve it: command and flag names, exit\n"
    "codes, coarse durations, transport, crash class names, and the musectl, Python, OS and\n"
    "CPU type. No prompts, paths, account details or machine identifiers.\n"
)
NOTICE_TEXT = _NOTICE_COMMON + (
    "Turn it off: musectl telemetry off, or set MUSECTL_TELEMETRY=0\n"
    "See exactly what is sent: musectl telemetry show"
)
NOTICE_TEXT_CONSENT = _NOTICE_COMMON + (
    "In your region nothing is sent unless you agree: musectl telemetry on\n"
    "(undo: musectl telemetry off). See what would be sent: musectl telemetry show"
)

_TABLES = (
    COUNTERS_SCHEMA,
    "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    (
        "CREATE TABLE IF NOT EXISTS reports "
        "(week TEXT PRIMARY KEY, report_id TEXT NOT NULL, sent_at TEXT)"
    ),
)
_SET_META = "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)"
_READ_META = "SELECT key, value FROM meta"
_DB_NAME = "telemetry.db"

Post = Callable[[bytes], int]


# --- region and consent ---------------------------------------------------------------


def _windows_zone() -> str | None:
    try:
        import winreg  # type: ignore[import-not-found]

        with winreg.OpenKey(  # type: ignore[attr-defined]
            winreg.HKEY_LOCAL_MACHINE,  # type: ignore[attr-defined]
            r"SYSTEM\CurrentControlSet\Control\TimeZoneInformation",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "TimeZoneKeyName")  # type: ignore[attr-defined]
        return value if isinstance(value, str) and value else None
    except (ImportError, OSError):
        return None


def _zoneinfo_name(path: str) -> str | None:
    """``Area/City`` from a path under a ``zoneinfo/`` folder; ``None`` for any other path."""
    parts = path.split("zoneinfo/", maxsplit=1)
    if len(parts) == 2 and parts[1]:
        return parts[1].removeprefix("posix/").removeprefix("right/")
    return None


def _posix_zone() -> str | None:
    # A copied (not linked) /etc/localtime must still fall back to /etc/timezone.
    with suppress(OSError):
        if zone := _zoneinfo_name(os.readlink(_LOCALTIME)):
            return zone
    try:
        return _TIMEZONE_FILE.read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None


def timezone_name() -> str | None:
    """The local time zone name from ``TZ`` or the OS; ``None`` when it cannot be read."""
    zone = os.environ.get("TZ", "").strip().removeprefix(":")
    if zone == _LOCALTIME:
        zone = ""  # the systemd form: use the system zone
    if zone.startswith("/"):
        return _zoneinfo_name(zone)
    if zone:
        return zone
    return _windows_zone() if sys.platform == "win32" else _posix_zone()


@cache
def _known_zones() -> frozenset[str]:
    """IANA zone names this system knows; empty without a time zone database."""
    import zoneinfo

    return frozenset(zoneinfo.available_timezones())


def consent_region() -> bool:
    """Whether uploads from this machine need explicit consent (EU/EEA or unknown zone)."""
    return consent_required(timezone_name(), _known_zones())


def consent_at(home: Path) -> datetime | None:
    """When consent to the current notice was given; ``None`` if absent or outdated."""
    try:
        stamp, *version = (home / CONSENT_FILE).read_text(encoding="utf-8").split()
        if version != [str(NOTICE_VERSION)]:
            return None
        moment = datetime.fromisoformat(stamp)
    except (OSError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _needs_consent(meta: dict[str, str]) -> bool:
    """Consent is needed if the notice decided so, or if the current zone needs it.

    The decision is stored when the notice is shown; a notice recorded without one is
    treated as needing consent. A later change of time zone never lifts it.
    """
    noticed = meta.get("notice_seen_version") is not None
    return (noticed and meta.get("consent_required") != "0") or consent_region()


def give_consent(home: Path, *, now: datetime | None = None) -> bool:
    """Record upload consent where it is needed; return whether it was recorded."""
    if not _needs_consent(_read_meta(home)):
        return False
    moment = now if now is not None else datetime.now(UTC)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    (home / CONSENT_FILE).write_text(
        f"{moment.isoformat()}\n{NOTICE_VERSION}", encoding="utf-8"
    )
    return True


def restart_upload_window(home: Path, *, now: datetime | None = None) -> None:
    """Send only weeks that start after ``now``, so no week from before an opt-out is sent."""
    if not (home / _DB_NAME).is_file():
        return
    moment = now if now is not None else datetime.now(UTC)
    with closing(_open(home)) as connection:
        connection.execute(_SET_META, ("notice_seen_at", moment.isoformat()))
        connection.execute("COMMIT")


def withdraw_consent(home: Path) -> None:
    """Remove recorded upload consent, if any."""
    (home / CONSENT_FILE).unlink(missing_ok=True)


# --- local state ----------------------------------------------------------------------


def _open(home: Path) -> sqlite3.Connection:
    connection = SqliteTelemetry(home).connect(create=False)
    connection.execute("BEGIN IMMEDIATE")
    for statement in _TABLES:
        connection.execute(statement)
    return connection


def _read_meta(home: Path) -> dict[str, str]:
    if not (home / _DB_NAME).is_file():
        return {}
    with closing(SqliteTelemetry(home).connect(create=False)) as connection:
        try:
            rows = connection.execute(_READ_META).fetchall()
        except sqlite3.OperationalError:
            return {}
    return {str(key): str(value) for key, value in rows}


def _in_ci() -> bool:
    return bool(os.environ.get("CI", "").strip())


def upload_disabled_reason(home: Path) -> str | None:
    """The first reason weekly uploads are off, or ``None`` when they are on."""
    try:
        status = telemetry_status(home)
        if not status.enabled:
            return f"telemetry disabled ({status.reason})"
        if _in_ci():
            return "CI"
        meta = _read_meta(home)
        if meta.get("stopped") == "1":
            return "stopped by the server"
        if meta.get("notice_seen_version") != str(NOTICE_VERSION):
            return "notice not shown yet"
        if _needs_consent(meta) and consent_at(home) is None:
            return CONSENT_REASON
        return None
    except Exception:  # noqa: BLE001 - uncertain state keeps uploads off
        return "local telemetry state unreadable"


def maybe_show_notice(
    home: Path, *, stream: TextIO | None = None, now: datetime | None = None
) -> bool:
    """Print the one-time notice on an interactive stderr and remember it was shown."""
    out = stream if stream is not None else sys.stderr
    try:
        if not out.isatty() or not telemetry_status(home).enabled or _in_ci():
            return False
        if not (home / _DB_NAME).is_file():
            return False
        if _read_meta(home).get("notice_seen_version") == str(NOTICE_VERSION):
            return False
        required = consent_region()
        print(NOTICE_TEXT_CONSENT if required else NOTICE_TEXT, file=out)
        moment = now if now is not None else datetime.now(UTC)
        with closing(_open(home)) as connection:
            connection.executemany(
                _SET_META,
                [
                    ("notice_seen_version", str(NOTICE_VERSION)),
                    ("notice_seen_at", moment.isoformat()),
                    ("consent_required", "1" if required else "0"),
                ],
            )
            connection.execute("COMMIT")
        return True
    except Exception:  # noqa: BLE001 - the notice must never affect a command
        return False


# --- due weeks ------------------------------------------------------------------------


def _cutoff(
    home: Path, meta: dict[str, str], *, ignore_consent: bool = False
) -> datetime | None:
    """Only weeks starting after this moment may be sent."""
    seen_at = meta.get("notice_seen_at")
    if meta.get("notice_seen_version") != str(NOTICE_VERSION) or seen_at is None:
        return None
    cutoff = datetime.fromisoformat(seen_at)
    if not ignore_consent and _needs_consent(meta):
        consent = consent_at(home)
        if consent is None:
            return None
        cutoff = max(cutoff, consent)
    return cutoff


def _due_weeks(
    connection: sqlite3.Connection, now: datetime, cutoff: datetime
) -> tuple[str | None, list[str]]:
    """The oldest unsent week due after ``cutoff``, and the older unsent weeks that the
    endpoint would refuse as too old."""
    rows = connection.execute(
        "SELECT DISTINCT counters.week FROM counters "
        "LEFT JOIN reports ON reports.week = counters.week "
        "WHERE reports.sent_at IS NULL ORDER BY counters.week"
    ).fetchall()
    oldest = week_start(iso_week(now)) - _MAX_WEEKS_BACK * _WEEK
    expired: list[str] = []
    for (raw_week,) in rows:
        week = str(raw_week)
        start = week_start(week)
        if start < oldest:
            expired.append(week)
        # A day of margin: a client clock running fast must not send an unfinished week.
        elif start > cutoff and start + _WEEK + _DAY <= now:
            return week, expired
    return None, expired


def _claim_week(
    connection: sqlite3.Connection, now: datetime, cutoff: datetime
) -> str | None:
    """Close the weeks too old to send and give the due week a stable report id."""
    due, expired = _due_weeks(connection, now, cutoff)
    connection.executemany(
        "INSERT INTO reports (week, report_id, sent_at) VALUES (?, ?, ?) "
        "ON CONFLICT(week) DO UPDATE SET sent_at = excluded.sent_at",
        [(week, str(uuid4()), now.isoformat()) for week in expired],
    )
    if due is not None:
        connection.execute(
            "INSERT OR IGNORE INTO reports (week, report_id) VALUES (?, ?)",
            (due, str(uuid4())),
        )
    return due


def _attempted_today(meta: dict[str, str], now: datetime) -> bool:
    last = meta.get("last_attempt")
    if last is None:
        return False
    moment = datetime.fromisoformat(last)
    return moment <= now < moment + _DAY


def claim_due_week(home: Path, now: datetime) -> str | None:
    """Claim today's single attempt for the next due week; ``None`` if nothing is due."""
    with closing(_open(home)) as connection:
        meta = dict(connection.execute(_READ_META).fetchall())
        cutoff = _cutoff(home, meta)
        due = None
        if cutoff is not None and not _attempted_today(meta, now):
            due = _claim_week(connection, now, cutoff)
        if due is not None:
            connection.execute(_SET_META, ("last_attempt", now.isoformat()))
        connection.execute("COMMIT")
    return due


def _version() -> str:
    from importlib import metadata

    try:
        return metadata.version("musectl")
    except metadata.PackageNotFoundError:
        return "unknown"


def _platform() -> Platform:
    import platform

    return Platform(
        version=_version(),
        python=f"{sys.version_info.major}.{sys.version_info.minor}",
        os=os_name(sys.platform),
        arch=arch_name(platform.machine()),
    )


def _week_body(
    connection: sqlite3.Connection, week: str, report_id: str
) -> dict[str, object]:
    counters: dict[str, dict[str, int]] = {}
    for metric, key, count in connection.execute(
        "SELECT metric, key, count FROM counters WHERE week = ?", (week,)
    ):
        counters.setdefault(str(metric), {})[str(key)] = int(count)
    return report_body(week, counters, report_id=report_id, platform=_platform())


def next_report(
    home: Path, now: datetime, *, ignore_consent: bool = False
) -> dict[str, object] | None:
    """The exact body the next upload would send; ``None`` if none is due. Read-only.

    The same cutoff as the sender applies, consent included; ``ignore_consent`` builds a
    preview for display only, before consent is given. A week not claimed yet shows
    ``REPORT_ID_PLACEHOLDER`` as its ``report_id``. Raises ``sqlite3.Error`` or
    ``ValueError`` when the local state cannot be read.
    """
    db = home / _DB_NAME
    if not telemetry_status(home).enabled or not db.is_file():
        return None
    uri = f"{db.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=2.0)) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
        if "meta" not in {str(name) for (name,) in tables}:
            return None  # the notice has never been shown
        meta = dict(connection.execute(_READ_META).fetchall())
        cutoff = _cutoff(home, meta, ignore_consent=ignore_consent)
        if cutoff is None or meta.get("stopped") == "1":
            return None
        due, _ = _due_weeks(connection, now, cutoff)
        if due is None:
            return None
        row = connection.execute(
            "SELECT report_id FROM reports WHERE week = ?", (due,)
        ).fetchone()
        return _week_body(
            connection, due, str(row[0]) if row else REPORT_ID_PLACEHOLDER
        )


# --- sending --------------------------------------------------------------------------


def post_report(body: bytes, *, endpoint: str = ENDPOINT) -> int:
    """POST ``body`` and return the HTTP status; redirects are not followed."""
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *_: object, **__: object) -> None:
            return None

    request = urllib.request.Request(  # noqa: S310 - fixed https endpoint
        endpoint,
        data=body,
        # Cloudflare rejects the default Python-urllib agent; the version is in the body.
        headers={
            "Content-Type": "application/json",
            "User-Agent": f"musectl/{_version()}",
        },
        method="POST",
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_S) as response:
            return int(response.status)
    except urllib.error.HTTPError as error:
        error.close()
        return int(error.code)


def _apply_reply(home: Path, week: str, status: int, now: datetime) -> None:
    with closing(_open(home)) as connection:
        if status == _STOPPED_STATUS:
            connection.execute(_SET_META, ("stopped", "1"))
        elif status not in _RETRY_STATUSES and status < 500:
            connection.execute(
                "UPDATE reports SET sent_at = ? WHERE week = ?", (now.isoformat(), week)
            )
        connection.execute("COMMIT")


def send(home: Path, week: str, *, post: Post = post_report) -> None:
    """Send the report for a claimed ``week`` and record the endpoint's reply. Never raises.

    410 stops uploads for good; 408, 429, 5xx and network errors leave the week for a
    later day; any other reply (2xx, 400, 413, ...) closes the week.
    """
    try:
        if upload_disabled_reason(home) is not None:
            return
        with closing(_open(home)) as connection:
            row = connection.execute(
                "SELECT report_id FROM reports WHERE week = ? AND sent_at IS NULL",
                (week,),
            ).fetchone()
            body = _week_body(connection, week, str(row[0])) if row else None
            connection.execute("COMMIT")
        if body is None:
            return
        status = post(json.dumps(body).encode())
        _apply_reply(home, week, status, datetime.now(UTC))
    except Exception:  # noqa: BLE001 - telemetry never fails anything
        return


def _spawn_sender(home: Path, week: str) -> None:
    env = os.environ.copy()
    env["MUSECTL_HOME"] = str(home.resolve())
    flags: dict[str, Any] = (
        {
            "creationflags": subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
            | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        }
        if sys.platform == "win32"
        else {"start_new_session": True}
    )
    subprocess.Popen(  # noqa: S603 - fixed module command with the current interpreter
        [sys.executable, "-P", "-m", "musectl.adapters.telemetry_upload", week],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        env=env,
        **flags,
    )


def maybe_upload(home: Path, *, now: datetime | None = None) -> bool:
    """Start one detached sender when a week is due; return whether one was started."""
    try:
        if upload_disabled_reason(home) is not None:
            return False
        week = claim_due_week(home, now if now is not None else datetime.now(UTC))
        if week is None:
            return False
        _spawn_sender(home, week)
        return True
    except Exception:  # noqa: BLE001 - telemetry never fails a command
        return False


def after_command(*, stream: TextIO | None = None) -> None:
    """Show the notice if it is due, then start an upload if a week is due. Never raises."""
    with suppress(Exception):
        home = default_home()
        maybe_show_notice(home, stream=stream)
        maybe_upload(home)


def main(argv: list[str]) -> int:
    """Entry point of the detached sender: send the claimed week given as the argument."""
    if len(argv) == 1 and _WEEK_PATTERN.fullmatch(argv[0]):
        send(default_home(), argv[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
