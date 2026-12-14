"""Unit tests for ``musectl telemetry status|show|on|off``."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from musectl.adapters.telemetry_sqlite import SqliteTelemetry
from musectl.cli import advice, build_parser, run
from musectl.domain.telemetry import TelemetryEvent, iso_week


def _no_deps() -> object:
    pytest.fail("offline telemetry command must not request deps")


def _clean_env(monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSECTL_TELEMETRY", raising=False)
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)
    return Path(os.environ["MUSECTL_HOME"])


def test_telemetry_status_reports_enabled_path_and_weeks_without_creating_db(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = _clean_env(monkeypatch)

    assert run(["telemetry", "status", "--json"], _no_deps) == 0  # type: ignore[arg-type]
    body = json.loads(capsys.readouterr().out)
    assert body == {
        "status": "ok",
        "enabled": True,
        "reason": "enabled",
        "database": str(home / "telemetry.db"),
        "weeks_stored": 0,
    }
    assert not (home / "telemetry.db").exists()

    assert run(["telemetry", "status"], _no_deps) == 0  # type: ignore[arg-type]
    text = capsys.readouterr().out
    assert "enabled" in text
    assert str(home / "telemetry.db") in text
    assert "Weeks:" in text


@pytest.mark.parametrize(
    ("env_name", "env_val", "expected_reason"),
    [
        ("MUSECTL_TELEMETRY", "0", "MUSECTL_TELEMETRY"),
        ("MUSECTL_TELEMETRY", "false", "MUSECTL_TELEMETRY"),
        ("MUSECTL_TELEMETRY", "off", "MUSECTL_TELEMETRY"),
        ("MUSECTL_TELEMETRY", "no", "MUSECTL_TELEMETRY"),
        ("DO_NOT_TRACK", "1", "DO_NOT_TRACK"),
        ("DO_NOT_TRACK", "yes", "DO_NOT_TRACK"),
    ],
)
def test_telemetry_status_explains_env_opt_out(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    env_name: str,
    env_val: str,
    expected_reason: str,
) -> None:
    _clean_env(monkeypatch)
    monkeypatch.setenv(env_name, env_val)

    assert run(["telemetry", "status", "--json"], _no_deps) == 0  # type: ignore[arg-type]
    body = json.loads(capsys.readouterr().out)
    assert body["enabled"] is False
    assert body["reason"] == expected_reason

    assert run(["telemetry", "status"], _no_deps) == 0  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert "disabled" in out
    assert expected_reason in out


def test_telemetry_off_on_and_delete_lifecycle(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = _clean_env(monkeypatch)
    store = SqliteTelemetry(home)
    store.record(TelemetryEvent(command="credits", flags=("--json",)))
    assert store.db_path.is_file()

    # Off without --delete creates sentinel and keeps DB.
    assert run(["telemetry", "off", "--json"], _no_deps) == 0  # type: ignore[arg-type]
    body = json.loads(capsys.readouterr().out)
    assert body == {
        "status": "ok",
        "enabled": False,
        "reason": "sentinel",
        "deleted": False,
    }
    assert store.sentinel_path.is_file()
    assert store.db_path.is_file()

    # Status reports sentinel reason and still counts stored weeks.
    assert run(["telemetry", "status", "--json"], _no_deps) == 0  # type: ignore[arg-type]
    status_body = json.loads(capsys.readouterr().out)
    assert status_body["enabled"] is False
    assert status_body["reason"] == "sentinel"
    assert status_body["weeks_stored"] == 1

    assert run(["telemetry", "status"], _no_deps) == 0  # type: ignore[arg-type]
    assert "telemetry.off" in capsys.readouterr().out

    # Off with --delete removes DB and WAL/SHM while keeping sentinel.
    assert run(["telemetry", "off", "--delete", "--json"], _no_deps) == 0  # type: ignore[arg-type]
    del_body = json.loads(capsys.readouterr().out)
    assert del_body["deleted"] is True
    assert store.sentinel_path.is_file()
    for suffix in ("", "-wal", "-shm"):
        assert not Path(f"{store.db_path}{suffix}").exists()

    # Second off --delete reports no database found.
    assert run(["telemetry", "off", "--delete"], _no_deps) == 0  # type: ignore[arg-type]
    assert "no database found" in capsys.readouterr().out.lower()

    # Off without --delete in text mode.
    assert run(["telemetry", "off"], _no_deps) == 0  # type: ignore[arg-type]
    assert "disabled" in capsys.readouterr().out.lower()

    # On removes sentinel and enables telemetry.
    assert run(["telemetry", "on", "--json"], _no_deps) == 0  # type: ignore[arg-type]
    on_body = json.loads(capsys.readouterr().out)
    assert on_body == {
        "status": "ok",
        "enabled": True,
        "reason": "enabled",
        "removed_sentinel": True,
    }
    assert not store.sentinel_path.exists()

    # On again in text mode when already enabled.
    assert run(["telemetry", "on"], _no_deps) == 0  # type: ignore[arg-type]
    assert "enabled" in capsys.readouterr().out.lower()

    # Telemetry commands themselves were never counted.
    assert not store.db_path.exists()


def test_telemetry_on_does_not_override_env_var_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = _clean_env(monkeypatch)
    SqliteTelemetry(home).disable()
    monkeypatch.setenv("DO_NOT_TRACK", "1")

    assert run(["telemetry", "on", "--json"], _no_deps) == 0  # type: ignore[arg-type]
    body = json.loads(capsys.readouterr().out)
    assert body == {
        "status": "ok",
        "enabled": False,
        "reason": "DO_NOT_TRACK",
        "removed_sentinel": True,
    }
    assert not (home / "telemetry.off").exists()

    # Run again in text mode without sentinel.
    assert run(["telemetry", "on"], _no_deps) == 0  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert "DO_NOT_TRACK" in out
    assert "disabled" in out.lower()

    # Also test text mode when sentinel IS removed while MUSECTL_TELEMETRY=0 is set.
    SqliteTelemetry(home).disable()
    monkeypatch.delenv("DO_NOT_TRACK")
    monkeypatch.setenv("MUSECTL_TELEMETRY", "0")
    assert run(["telemetry", "on"], _no_deps) == 0  # type: ignore[arg-type]
    out2 = capsys.readouterr().out
    assert "MUSECTL_TELEMETRY" in out2
    assert "removed" in out2.lower()


def test_telemetry_show_groups_by_week_and_metric_and_respects_weeks(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = _clean_env(monkeypatch)

    # Empty state creates no DB.
    assert run(["telemetry", "show"], _no_deps) == 0  # type: ignore[arg-type]
    assert capsys.readouterr().out.strip() == "No telemetry recorded."
    assert not (home / "telemetry.db").exists()

    # Seed 5 consecutive ISO weeks.
    store = SqliteTelemetry(home)
    base = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    weeks = []
    for offset in range(5):
        moment = base - timedelta(weeks=offset)
        weeks.append(iso_week(moment))
        store.record(
            TelemetryEvent(
                command="credits",
                flags=("--json",),
                duration_seconds=0.5,
            ),
            now=moment,
        )

    # Default --weeks is 4.
    assert run(["telemetry", "show", "--json"], _no_deps) == 0  # type: ignore[arg-type]
    body = json.loads(capsys.readouterr().out)
    assert body["status"] == "ok"
    assert list(body["weeks"]) == weeks[:4]
    assert body["weeks"][weeks[0]]["command"] == {"credits": 1}

    # Custom --weeks 2 in text mode.
    assert run(["telemetry", "show", "--weeks", "2"], _no_deps) == 0  # type: ignore[arg-type]
    text = capsys.readouterr().out
    assert weeks[0] in text
    assert weeks[1] in text
    assert weeks[2] not in text
    assert "credits: 1" in text

    # Non-positive --weeks is refused with exit 2.
    assert run(["telemetry", "show", "--weeks", "0", "--json"], _no_deps) == 2  # type: ignore[arg-type]
    err = json.loads(capsys.readouterr().out)
    assert err["status"] == "fail"
    assert err["error"]["type"].endswith("#invalid-input")

    # Running show did not add telemetry commands to counters.
    assert store.counters(10)[weeks[0]]["command"] == {"credits": 1}


def test_telemetry_off_delete_text_output_when_db_deleted(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = _clean_env(monkeypatch)
    SqliteTelemetry(home).record(TelemetryEvent(command="credits"))
    assert run(["telemetry", "off", "--delete"], _no_deps) == 0  # type: ignore[arg-type]
    out = capsys.readouterr().out.lower()
    assert "disabled" in out
    assert "deleted" in out


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (
            ["telemetry"],
            "`musectl telemetry` needs a subcommand: status, show, on, off",
        ),
        (["telemetyr", "status"], "Did you mean: musectl telemetry status"),
        (
            ["telemetry", "show", "--wekes", "4"],
            "Did you mean: musectl telemetry show --weeks 4",
        ),
        (
            ["telemetry", "off", "--deltee"],
            "Did you mean: musectl telemetry off --delete",
        ),
    ],
)
def test_telemetry_advice_and_typo_repairs(argv: list[str], expected: str) -> None:
    note = advice.advise(build_parser(), argv) or ""
    assert expected in note
