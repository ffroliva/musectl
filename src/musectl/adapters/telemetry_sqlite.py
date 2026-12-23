"""SQLite storage for weekly local usage counters.

All writes are fail-open and bounded by a 0.2 s SQLite busy timeout. ``sqlite3``
is imported lazily inside database operations so disabled runs never load it.
"""

from __future__ import annotations

import os
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from musectl.adapters.session_store import default_home
from musectl.domain.problem import invalid_input
from musectl.domain.telemetry import (
    TelemetryEvent,
    TelemetryStatus,
    env_disabled_reason,
    event_counters,
    iso_week,
    retention_cutoff,
)

if TYPE_CHECKING:
    import sqlite3

TELEMETRY_DB = "telemetry.db"
SENTINEL_NAME = "telemetry.off"
_TIMEOUT_S = 0.2
_BUSY_TIMEOUT_MS = 200
_MAX_SQLITE_LIMIT = 2**63 - 1

COUNTERS_SCHEMA = """CREATE TABLE IF NOT EXISTS counters (
    week TEXT NOT NULL,
    metric TEXT NOT NULL,
    key TEXT NOT NULL,
    count INTEGER NOT NULL,
    PRIMARY KEY (week, metric, key)
)"""

_UPSERT = (
    "INSERT INTO counters (week, metric, key, count) VALUES (?, ?, ?, 1) "
    "ON CONFLICT (week, metric, key) DO UPDATE SET count = count + 1"
)


def _env_disabled() -> TelemetryStatus | None:
    reason = env_disabled_reason(
        os.environ.get("MUSECTL_TELEMETRY"),
        os.environ.get("DO_NOT_TRACK"),
    )
    if reason is not None:
        return TelemetryStatus(enabled=False, reason=reason)
    return None


def telemetry_status(home: Path) -> TelemetryStatus:
    """Return whether local telemetry is enabled for ``home`` and why."""
    env_status = _env_disabled()
    if env_status is not None:
        return env_status
    if (home / SENTINEL_NAME).is_file():
        return TelemetryStatus(enabled=False, reason="sentinel")
    return TelemetryStatus(enabled=True, reason="enabled")


def _create_private_file(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
        except FileExistsError:
            pass
    if os.name == "posix":
        os.chmod(path, 0o600)


class SqliteTelemetry:
    """Local weekly aggregated counters in ``<home>/telemetry.db``."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.db_path = home / TELEMETRY_DB
        self.sentinel_path = home / SENTINEL_NAME

    def status(self) -> TelemetryStatus:
        """Return whether recording is currently enabled and why."""
        return telemetry_status(self.home)

    def connect(self, *, create: bool) -> sqlite3.Connection:
        import sqlite3

        if create:
            _create_private_file(self.db_path)
        connection = sqlite3.connect(
            self.db_path, timeout=_TIMEOUT_S, isolation_level=None
        )
        connection.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        return connection

    def record(self, event: TelemetryEvent, *, now: datetime | None = None) -> None:
        """Record ``event`` counters in the current ISO week. Never raises."""
        if not self.status().enabled:
            return
        import sqlite3

        moment = now if now is not None else datetime.now(UTC)
        week = iso_week(moment)
        cutoff = retention_cutoff(moment)
        pairs = event_counters(event)

        connection: sqlite3.Connection | None = None
        try:
            connection = self.connect(create=True)
            # The switch fails at once while another first writer holds the file. WAL is
            # optional here; BEGIN IMMEDIATE waits for that writer.
            with suppress(sqlite3.OperationalError):
                connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(COUNTERS_SCHEMA)
            connection.executemany(
                _UPSERT, [(week, metric, key) for metric, key in pairs]
            )
            connection.execute("DELETE FROM counters WHERE week < ?", (cutoff,))
            connection.execute("COMMIT")
        except Exception:  # noqa: BLE001 - telemetry is strictly fail-open
            if connection is not None and connection.in_transaction:
                with suppress(Exception):
                    connection.execute("ROLLBACK")
        finally:
            if connection is not None:
                with suppress(Exception):
                    connection.close()

    def weeks_stored(self) -> int:
        """Return the number of distinct ISO weeks stored, or 0 if absent/unreadable."""
        if not self.db_path.is_file():
            return 0
        connection: sqlite3.Connection | None = None
        try:
            connection = self.connect(create=False)
            has_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='counters'"
            ).fetchone()
            if has_table is None:
                return 0
            row = connection.execute(
                "SELECT COUNT(DISTINCT week) FROM counters"
            ).fetchone()
            return int(row[0]) if row else 0
        except Exception:  # noqa: BLE001 - status stays usable even if the DB is corrupt
            return 0
        finally:
            if connection is not None:
                with suppress(Exception):
                    connection.close()

    def counters(self, weeks: int = 4) -> dict[str, dict[str, dict[str, int]]]:
        """Return counters grouped by ISO week (newest first) and metric."""
        if weeks < 1:
            raise invalid_input("--weeks must be at least 1")
        if not self.db_path.is_file():
            return {}
        import sqlite3

        connection: sqlite3.Connection | None = None
        try:
            connection = self.connect(create=False)
            has_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='counters'"
            ).fetchone()
            if has_table is None:
                return {}
            limit = min(weeks, _MAX_SQLITE_LIMIT)
            week_rows = connection.execute(
                "SELECT DISTINCT week FROM counters ORDER BY week DESC LIMIT ?",
                (limit,),
            ).fetchall()
            selected = [str(row[0]) for row in week_rows]
            if not selected:
                return {}
            placeholders = ", ".join("?" for _ in selected)
            rows = connection.execute(
                f"SELECT week, metric, key, count FROM counters "  # noqa: S608 - placeholders only
                f"WHERE week IN ({placeholders}) "
                "ORDER BY week DESC, metric ASC, key ASC",
                selected,
            ).fetchall()
            grouped: dict[str, dict[str, dict[str, int]]] = {w: {} for w in selected}
            for week, metric, key, count in rows:
                grouped[str(week)].setdefault(str(metric), {})[str(key)] = int(count)
            return grouped
        except (OSError, sqlite3.Error, ValueError, TypeError):
            raise invalid_input("telemetry database could not be read") from None
        finally:
            if connection is not None:
                with suppress(Exception):
                    connection.close()

    def enable(self) -> tuple[bool, TelemetryStatus]:
        """Remove the opt-out sentinel file and return ``(removed, status)``."""
        try:
            self.sentinel_path.unlink()
            removed = True
        except FileNotFoundError:
            removed = False
        except OSError:
            raise invalid_input("telemetry opt-out file could not be removed") from None
        return removed, self.status()

    def disable(self, *, delete: bool = False) -> tuple[bool, TelemetryStatus]:
        """Create the opt-out sentinel file and optionally delete the database."""
        try:
            _create_private_file(self.sentinel_path)
        except OSError:
            raise invalid_input("telemetry opt-out file could not be created") from None
        deleted = False
        if delete:
            failed = False
            for suffix in ("", "-wal", "-shm", "-journal"):
                candidate = Path(f"{self.db_path}{suffix}")
                try:
                    candidate.unlink()
                    deleted = True
                except FileNotFoundError:
                    pass
                except OSError:
                    failed = True
            if failed:
                raise invalid_input("telemetry database could not be deleted") from None
        return deleted, self.status()


def record_telemetry(event: TelemetryEvent, *, home: Path | None = None) -> None:
    """Record ``event`` into the local telemetry database if enabled. Never raises."""
    try:
        if _env_disabled() is not None:
            return
        target_home = home if home is not None else default_home()
        SqliteTelemetry(target_home).record(event)
    except Exception:  # noqa: BLE001 - telemetry is strictly fail-open
        return
