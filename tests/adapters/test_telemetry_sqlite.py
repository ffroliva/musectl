"""Tests for the SQLite local telemetry adapter."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from musectl.adapters.telemetry_sqlite import SqliteTelemetry, record_telemetry
from musectl.domain.problem import MuseProblem
from musectl.domain.telemetry import TelemetryEvent, iso_week


def _sample_event(**overrides: object) -> TelemetryEvent:
    base: dict[str, object] = {
        "command": "credits",
        "flags": ("--json",),
        "exit_code": 0,
        "problem_slug": None,
        "duration_seconds": 1.2,
        "surface": "cli",
    }
    base.update(overrides)
    return TelemetryEvent(**base)  # type: ignore[arg-type]


def test_record_accumulates_weekly_counters_in_wal_mode(tmp_path: Path) -> None:
    home = tmp_path / "home"
    store = SqliteTelemetry(home)
    moment = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
    week = iso_week(moment)

    store.record(_sample_event(), now=moment)
    store.record(
        _sample_event(
            command="voice tts",
            flags=("--voice", "--json"),
            duration_seconds=45.0,
            transport="browser",
            fallback=True,
        ),
        now=moment,
    )

    assert store.db_path == home / "telemetry.db"
    assert store.db_path.is_file()
    conn = sqlite3.connect(store.db_path)
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert mode.lower() == "wal"
    finally:
        conn.close()

    data = store.counters(4)
    assert data == {
        week: {
            "command": {"credits": 1, "voice tts": 1},
            "duration": {"<10s": 1, "<1m": 1},
            "exit": {"0:ok": 2},
            "fallback": {"used": 1},
            "flag": {"--json": 2, "--voice": 1},
            "surface": {"cli": 2},
            "transport": {"browser": 1},
        }
    }
    assert store.weeks_stored() == 1


def test_database_is_created_with_0600_mode_on_posix(tmp_path: Path) -> None:
    store = SqliteTelemetry(tmp_path / "home")
    store.record(_sample_event())
    if os.name == "posix":
        assert store.db_path.stat().st_mode & 0o777 == 0o600


def test_retention_deletes_rows_older_than_53_iso_weeks_on_write(
    tmp_path: Path,
) -> None:
    store = SqliteTelemetry(tmp_path / "home")
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    old_week = iso_week(now - timedelta(weeks=53))
    edge_week = iso_week(now - timedelta(weeks=52))
    current_week = iso_week(now)

    store.record(_sample_event(), now=now - timedelta(weeks=53))
    store.record(_sample_event(), now=now - timedelta(weeks=52))
    # Now write at current time: rows older than 53 ISO weeks are pruned.
    store.record(_sample_event(), now=now)

    stored_weeks = set(store.counters(100))
    assert old_week not in stored_weeks
    assert edge_week in stored_weeks
    assert current_week in stored_weeks
    assert store.weeks_stored() == 2


@pytest.mark.sharpit(allow_swallowed=True, reason="telemetry never fails a command")
def test_fail_open_on_corrupt_database(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "telemetry.db").write_bytes(b"not a valid sqlite database")
    store = SqliteTelemetry(home)

    # Recording swallows corruption silently.
    store.record(_sample_event())
    # Status still works and reports 0 stored weeks.
    assert store.weeks_stored() == 0
    # Explicit read reports a MuseProblem without raw filesystem details.
    with pytest.raises(MuseProblem) as exc:
        store.counters(4)
    assert exc.value.problem.exit_code == 2


@pytest.mark.sharpit(allow_swallowed=True, reason="telemetry never fails a command")
def test_fail_open_on_locked_database_within_timeout(tmp_path: Path) -> None:
    home = tmp_path / "home"
    store = SqliteTelemetry(home)
    store.record(_sample_event())

    blocker = sqlite3.connect(store.db_path, isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        started = time.monotonic()
        store.record(_sample_event(command="history list"))
        elapsed = time.monotonic() - started
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()

    # Must give up shortly after the 0.2s SQLite timeout.
    assert elapsed < 1.5
    # Original row remains intact; locked write was dropped cleanly.
    weeks = store.counters(4)
    only_week = next(iter(weeks.values()))
    assert only_week["command"] == {"credits": 1}


def test_fail_open_on_unwritable_home(tmp_path: Path) -> None:
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("file", encoding="utf-8")
    store = SqliteTelemetry(blocker / "nested")

    store.record(_sample_event())
    assert store.weeks_stored() == 0
    assert store.counters(4) == {}


def test_opt_out_via_env_and_sentinel_skips_writes_and_keeps_sentinel_on_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    store = SqliteTelemetry(home)

    monkeypatch.setenv("MUSECTL_TELEMETRY", "0")
    assert store.status().enabled is False
    assert store.status().reason == "MUSECTL_TELEMETRY"
    store.record(_sample_event())
    assert not store.db_path.exists()

    monkeypatch.delenv("MUSECTL_TELEMETRY")
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    assert store.status().enabled is False
    assert store.status().reason == "DO_NOT_TRACK"
    store.record(_sample_event())
    assert not store.db_path.exists()

    monkeypatch.delenv("DO_NOT_TRACK")
    store.record(_sample_event())
    assert store.db_path.is_file()

    deleted, status = store.disable(delete=True)
    assert deleted is True
    assert status.enabled is False
    assert status.reason == "sentinel"
    assert store.sentinel_path.is_file()
    for suffix in ("", "-wal", "-shm"):
        assert not Path(f"{store.db_path}{suffix}").exists()

    # Subsequent record stays disabled because sentinel persists outside DB.
    store.record(_sample_event())
    assert not store.db_path.exists()

    # Enabling removes sentinel and allows recording again.
    removed, enabled_status = store.enable()
    assert removed is True
    assert enabled_status.enabled is True
    assert not store.sentinel_path.exists()
    store.record(_sample_event())
    assert store.db_path.is_file()


def test_disabled_record_never_imports_sqlite3(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "telemetry.off").write_text("", encoding="utf-8")

    for extra_env in (
        {"MUSECTL_TELEMETRY": "0"},
        {"DO_NOT_TRACK": "1"},
        {},
    ):
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("MUSECTL_TELEMETRY", "DO_NOT_TRACK")
        }
        env["MUSECTL_HOME"] = str(home)
        env.update(extra_env)
        code = (
            "import sys; "
            "from musectl.adapters.telemetry_sqlite import record_telemetry; "
            "from musectl.domain.telemetry import TelemetryEvent; "
            "record_telemetry(TelemetryEvent(command='credits')); "
            "print('sqlite3' in sys.modules)"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        assert proc.stdout.strip() == "False", extra_env
    assert not (home / "telemetry.db").exists()


def test_record_telemetry_uses_default_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("MUSECTL_HOME", str(home))
    monkeypatch.delenv("MUSECTL_TELEMETRY", raising=False)
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)

    record_telemetry(_sample_event(command="history list"))
    assert SqliteTelemetry(home).weeks_stored() == 1


def test_empty_database_without_table_or_rows_returns_empty(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    db_path = home / "telemetry.db"
    conn = sqlite3.connect(db_path)
    conn.close()

    store = SqliteTelemetry(home)
    assert store.weeks_stored() == 0
    assert store.counters(4) == {}

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE counters ("
            "week TEXT NOT NULL, metric TEXT NOT NULL, key TEXT NOT NULL, "
            "count INTEGER NOT NULL, PRIMARY KEY (week, metric, key))"
        )
        conn.commit()
    finally:
        conn.close()

    assert store.weeks_stored() == 0
    assert store.counters(4) == {}


def test_counters_rejects_non_positive_weeks(tmp_path: Path) -> None:
    store = SqliteTelemetry(tmp_path / "home")
    with pytest.raises(MuseProblem) as exc:
        store.counters(0)
    assert exc.value.problem.exit_code == 2


def test_enable_and_disable_edge_and_error_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    store = SqliteTelemetry(home)

    # Enable when no sentinel exists returns removed=False.
    removed, status = store.enable()
    assert removed is False
    assert status.enabled is True

    # Disable without delete keeps existing database.
    store.record(_sample_event())
    deleted, off_status = store.disable(delete=False)
    assert deleted is False
    assert off_status.enabled is False
    assert store.db_path.is_file()

    # Failure removing sentinel raises MuseProblem (exit 2).
    def fail_unlink(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError("held")

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    with pytest.raises(MuseProblem) as exc:
        store.enable()
    assert exc.value.problem.exit_code == 2

    # Failure deleting database files raises MuseProblem (exit 2).
    with pytest.raises(MuseProblem) as exc2:
        store.disable(delete=True)
    assert exc2.value.problem.exit_code == 2


def test_disable_raises_problem_when_home_unwritable(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    store = SqliteTelemetry(blocker / "nested")
    with pytest.raises(MuseProblem) as exc:
        store.disable()
    assert exc.value.problem.exit_code == 2


def test_posix_chmod_and_creation_race(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.adapters import telemetry_sqlite

    chmods: list[tuple[str, int]] = []
    real_open = os.open

    def racing_open(path: object, flags: int, mode: int = 0o600) -> int:
        # Simulate another process creating the file right before O_EXCL open.
        Path(os.fspath(path)).write_bytes(b"")  # type: ignore[arg-type]
        return real_open(path, flags, mode)  # type: ignore[arg-type]

    monkeypatch.setattr(telemetry_sqlite.os, "name", "posix")
    monkeypatch.setattr(
        telemetry_sqlite.os, "chmod", lambda p, m: chmods.append((os.fspath(p), m))
    )
    monkeypatch.setattr(telemetry_sqlite.os, "open", racing_open)

    store = SqliteTelemetry(tmp_path / "home")
    store.record(_sample_event())
    assert (str(store.db_path), 0o600) in chmods


def test_record_rolls_back_mid_transaction_error_silently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SqliteTelemetry(tmp_path / "home")
    store.record(_sample_event())

    real_connect = sqlite3.connect

    class FailingConn(sqlite3.Connection):
        def executemany(self, sql, parameters):  # type: ignore[override]
            raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(
        sqlite3,
        "connect",
        lambda *a, **kw: real_connect(*a, factory=FailingConn, **kw),
    )
    store.record(_sample_event(command="history list"))
    assert store.weeks_stored() == 1


def test_record_telemetry_swallows_home_lookup_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from musectl.adapters import telemetry_sqlite

    monkeypatch.delenv("MUSECTL_TELEMETRY", raising=False)
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)
    monkeypatch.setattr(
        telemetry_sqlite,
        "default_home",
        lambda: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    record_telemetry(_sample_event())


@pytest.mark.skipif(
    "config.getoption('--sharpit', False)",
    reason="sharpit replaces sqlite3.connect as well",
)
def test_record_counts_when_the_switch_to_wal_is_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SqliteTelemetry(tmp_path / "home")
    store.db_path.parent.mkdir()
    real_connect = sqlite3.connect
    # Another first writer holds the new database, still in rollback-journal mode.
    other = real_connect(store.db_path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")

    class OtherFinishes(sqlite3.Connection):
        def execute(self, sql, *args):  # type: ignore[override]
            if sql == "BEGIN IMMEDIATE":
                other.close()
            return super().execute(sql, *args)

    monkeypatch.setattr(
        sqlite3,
        "connect",
        lambda *a, **kw: real_connect(*a, factory=OtherFinishes, **kw),
    )
    try:
        store.record(_sample_event())
    finally:
        other.close()
    assert store.weeks_stored() == 1
