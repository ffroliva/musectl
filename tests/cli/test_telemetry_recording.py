"""Tests for automatic local telemetry recording in CLI and MCP."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from musectl.adapters.telemetry_sqlite import SqliteTelemetry
from musectl.cli import Deps, Result, run
from musectl.domain.problem import not_logged_in
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway


def _latest_counters(home: Path) -> dict[str, dict[str, int]]:
    weeks = SqliteTelemetry(home).counters(4)
    assert len(weeks) == 1
    return next(iter(weeks.values()))


def test_import_cli_does_not_import_sqlite3() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import musectl.cli, sys; print('sqlite3' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert proc.stdout.strip() == "False"


@pytest.mark.parametrize(
    "argv",
    [
        ["--help"],
        ["--version"],
        ["docs"],
        ["docs", "usage"],
        ["documentation"],
        ["unknown-command"],
        ["video", "t2v"],
        ["video", "t2v", "--json"],
    ],
    ids=str,
)
def test_help_version_docs_and_parse_errors_skip_telemetry_and_sqlite3(
    tmp_path: Path, argv: list[str]
) -> None:
    home = tmp_path / "home"
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("MUSECTL_TELEMETRY", "DO_NOT_TRACK")
    }
    env["MUSECTL_HOME"] = str(home)
    code = (
        "import sys\n"
        "from musectl import cli\n"
        f"sys.argv = ['musectl', *{argv!r}]\n"
        "try:\n"
        "    cli.main()\n"
        "except SystemExit:\n"
        "    pass\n"
        "print('sqlite3' in sys.modules)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert proc.stdout.splitlines()[-1].strip() == "False"
    assert not (home / "telemetry.db").exists()


def test_cli_records_command_flags_exit_duration_and_surface(
    tmp_path: Path, deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    home = Path(os.environ["MUSECTL_HOME"])
    code = run(
        [
            "voice",
            "tts",
            "hello world --not-a-flag",
            "--voice=Helio",
            "--out-dir",
            str(tmp_path / "out"),
            "--json",
        ],
        deps,
    )
    assert code == 0
    capsys.readouterr()

    metrics = _latest_counters(home)
    assert metrics["command"] == {"voice tts": 1}
    assert metrics["flag"] == {"--json": 1, "--out-dir": 1, "--voice": 1}
    assert metrics["exit"] == {"0:ok": 1}
    assert metrics["duration"] == {"<10s": 1}
    assert metrics["surface"] == {"cli": 1}
    assert "transport" not in metrics
    assert "fallback" not in metrics
    assert "crash" not in metrics


def test_cli_records_canonical_long_flags_and_stops_at_double_dash(
    tmp_path: Path, deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    home = Path(os.environ["MUSECTL_HOME"])
    code = run(
        [
            "image",
            "t2i",
            "--out",
            str(tmp_path / "imgs"),
            "--",
            "--json",
        ],
        deps,
    )
    # FakeGateway returns MP3 bytes for an image request -> exit 43 (output-mismatch).
    assert code == 43
    capsys.readouterr()

    metrics = _latest_counters(home)
    assert metrics["command"] == {"image t2i": 1}
    assert metrics["flag"] == {"--out-dir": 1}
    assert metrics["exit"] == {"43:output-mismatch": 1}


def test_cli_records_problem_interrupt_and_crash_sanitized(
    deps: Deps,
    gateway: FakeGateway,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = Path(os.environ["MUSECTL_HOME"])

    gateway.error = not_logged_in("no session")
    assert run(["credits", "--json"], deps) == 3
    capsys.readouterr()

    gateway.error = KeyboardInterrupt()
    assert run(["credits"], deps) == 130
    capsys.readouterr()

    gateway.error = RuntimeError("https://muse.ai/c/secret-url /private/dir")
    assert run(["credits"], deps) == 1
    capsys.readouterr()

    # Also test an unexpected exception originating inside musectl.*.
    async def bad_login(_timeout_s: float) -> Any:
        return None  # triggers TypeError unpacking inside musectl.cli.auth._login

    gateway.error = None
    monkeypatch.setattr(gateway, "login", bad_login)
    assert run(["auth", "login"], deps) == 1
    capsys.readouterr()

    metrics = _latest_counters(home)
    assert metrics["command"] == {"auth login": 1, "credits": 3}
    assert metrics["exit"] == {
        "1:unexpected": 2,
        "130:interrupted": 1,
        "3:not-logged-in": 1,
    }
    assert metrics["crash"] == {
        "RuntimeError:<external>": 1,
        "TypeError:_login": 1,
    }


def test_cli_records_optional_transport_and_fallback_from_result(
    deps: Deps,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from musectl.cli import credits as credits_cli

    async def with_transport(args: Any, d: Any) -> Result:
        return Result(
            {"status": "ok"},
            "ok",
            transport="noise",
            fallback=True,
        )

    monkeypatch.setattr(credits_cli, "_credits", with_transport)
    assert run(["credits"], deps) == 0
    assert capsys.readouterr().out == "ok\n"

    metrics = _latest_counters(Path(os.environ["MUSECTL_HOME"]))
    assert metrics["transport"] == {"noise": 1}
    assert metrics["fallback"] == {"used": 1}


@pytest.mark.sharpit(allow_swallowed=True, reason="telemetry never fails a command")
def test_cli_is_fail_open_when_telemetry_db_is_corrupt_or_locked(
    deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    home = Path(os.environ["MUSECTL_HOME"])
    home.mkdir(parents=True, exist_ok=True)
    db = home / "telemetry.db"
    db.write_bytes(b"corrupt")

    assert run(["credits", "--json"], deps) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out)["plan"] == "Muse Free"

    db.unlink()
    assert run(["credits", "--json"], deps) == 0
    capsys.readouterr()

    blocker = sqlite3.connect(db, isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        assert run(["credits", "--json"], deps) == 0
        captured = capsys.readouterr()
        assert captured.err == ""
        assert json.loads(captured.out)["plan"] == "Muse Free"
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()


def test_mcp_tool_calls_record_surface_mcp_and_tool_name(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.adapters import telemetry_upload

    monkeypatch.setattr(
        telemetry_upload, "after_command", lambda: pytest.fail("MCP must not upload")
    )
    home = Path(os.environ["MUSECTL_HOME"])
    server = build_server(McpSettings(tmp_path / "out", no_spend=False), deps)

    async def call_tools() -> None:
        async with Client(server) as client:
            res_ok = await client.call_tool("musectl_get_credits", {})
            assert not res_ok.is_error
            gateway.error = RuntimeError("https://muse.ai/c/secret")
            res_err = await client.call_tool("musectl_auth_status", {})
            assert res_err.is_error

    asyncio.run(call_tools())

    metrics = _latest_counters(home)
    assert metrics["surface"] == {"mcp": 2}
    assert metrics["command"] == {
        "musectl_auth_status": 1,
        "musectl_get_credits": 1,
    }
    assert metrics["exit"] == {"0:ok": 1, "1:unexpected": 1}
    assert metrics["crash"] == {"RuntimeError:<external>": 1}


def test_cli_flag_extraction_resolves_abbreviated_long_options(
    deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    home = Path(os.environ["MUSECTL_HOME"])
    assert run(["credits", "--jso"], deps) == 0
    capsys.readouterr()

    metrics = _latest_counters(home)
    assert metrics["flag"] == {"--json": 1}


def test_mcp_and_cli_swallow_unexpected_telemetry_hook_failure(
    tmp_path: Path,
    deps: Deps,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from musectl.adapters import telemetry_sqlite
    from musectl.mcp.result import answer

    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("hook failure")

    monkeypatch.setattr(telemetry_sqlite, "record_telemetry", explode)

    assert run(["credits", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["plan"] == "Muse Free"

    server = build_server(McpSettings(tmp_path / "out", no_spend=False), deps)

    async def call() -> None:
        async with Client(server) as client:
            res = await client.call_tool("musectl_get_credits", {})
            assert not res.is_error
        # Direct answer() without a tool name skips telemetry cleanly.
        direct = await answer(lambda: Result({"status": "ok"}, "ok"))
        assert not direct.is_error

    asyncio.run(call())


def test_a_recorded_cli_command_hands_over_to_the_weekly_upload(
    deps: Deps, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from musectl.adapters import telemetry_upload

    calls: list[str] = []
    monkeypatch.setattr(telemetry_upload, "after_command", lambda: calls.append("x"))

    assert run(["history", "list", "--json"], deps) == 0
    assert run(["docs"], deps) == 0
    assert run(["telemetry", "status"], deps) == 0
    capsys.readouterr()

    assert calls == ["x"]
