"""Tests for the weekly telemetry upload: notice, consent, due weeks and sending.

No test contacts the real endpoint: sending goes through a fake ``post`` or a local
HTTP server bound to 127.0.0.1.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import threading
import types
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from musectl.adapters import telemetry_upload as upload
from musectl.adapters.telemetry_sqlite import SqliteTelemetry
from musectl.domain.telemetry import TelemetryEvent

NOTICE_AT = datetime(2026, 11, 1, 12, tzinfo=UTC)  # Sunday of 2026-W44
IN_W45 = datetime(2026, 11, 4, tzinfo=UTC)
IN_W46 = datetime(2026, 11, 11, tzinfo=UTC)
NOW = datetime(2026, 11, 20, tzinfo=UTC)  # 2026-W47, still running


class _Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, known_zones: None) -> Path:
    for name in ("MUSECTL_TELEMETRY", "DO_NOT_TRACK", "CI"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TZ", "America/New_York")
    return Path(os.environ["MUSECTL_HOME"])


def _record(home: Path, *moments: datetime) -> None:
    for moment in moments:
        SqliteTelemetry(home).record(
            TelemetryEvent(command="chat list", flags=("--json",)), now=moment
        )


def _noticed(home: Path, at: datetime = NOTICE_AT) -> None:
    _record(home, at)
    assert upload.maybe_show_notice(home, stream=_Tty(), now=at)


def test_notice_prints_once_on_an_interactive_stderr(home: Path) -> None:
    _record(home, NOTICE_AT)
    stream = _Tty()

    assert upload.maybe_show_notice(home, stream=stream, now=NOTICE_AT)
    assert "musectl telemetry off" in stream.getvalue()
    assert not upload.maybe_show_notice(home, stream=_Tty(), now=NOTICE_AT)


def test_notice_in_a_consent_region_asks_for_consent(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")
    _record(home, NOTICE_AT)
    stream = _Tty()

    assert upload.maybe_show_notice(home, stream=stream, now=NOTICE_AT)
    assert "nothing is sent unless you agree" in stream.getvalue()


@pytest.mark.parametrize(
    ("env", "value"),
    [("MUSECTL_TELEMETRY", "0"), ("DO_NOT_TRACK", "1"), ("CI", "true")],
)
def test_notice_is_not_shown_when_off_or_in_ci(
    home: Path, monkeypatch: pytest.MonkeyPatch, env: str, value: str
) -> None:
    _record(home, NOTICE_AT)
    monkeypatch.setenv(env, value)

    assert not upload.maybe_show_notice(home, stream=_Tty())


def test_notice_needs_a_terminal_and_a_database(home: Path) -> None:
    assert not upload.maybe_show_notice(home, stream=_Tty())
    _record(home, NOTICE_AT)
    assert not upload.maybe_show_notice(home, stream=io.StringIO())


def test_upload_reasons_in_order(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert upload.upload_disabled_reason(home) == "notice not shown yet"
    _noticed(home)
    assert upload.upload_disabled_reason(home) is None

    monkeypatch.setenv("TZ", "Europe/Berlin")
    assert "consent needed" in str(upload.upload_disabled_reason(home))
    assert upload.give_consent(home)
    assert upload.upload_disabled_reason(home) is None

    monkeypatch.setenv("CI", "1")
    assert upload.upload_disabled_reason(home) == "CI"
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    assert upload.upload_disabled_reason(home) == "telemetry disabled (DO_NOT_TRACK)"


def test_unreadable_state_keeps_uploads_off(home: Path) -> None:
    home.mkdir(parents=True, exist_ok=True)
    (home / "telemetry.db").write_bytes(b"not a database at all, not even close")

    assert upload.upload_disabled_reason(home) == "local telemetry state unreadable"


def test_consent_outside_the_region_is_not_recorded(home: Path) -> None:
    assert not upload.give_consent(home)
    assert not (home / upload.CONSENT_FILE).exists()


def test_consent_to_an_older_notice_does_not_count(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Paris")
    home.mkdir(parents=True, exist_ok=True)
    (home / upload.CONSENT_FILE).write_text("2026-11-01T00:00:00\n0", encoding="utf-8")
    assert upload.consent_at(home) is None

    upload.give_consent(home, now=NOTICE_AT)
    assert upload.consent_at(home) == NOTICE_AT
    upload.withdraw_consent(home)
    assert upload.consent_at(home) is None


def test_claim_takes_completed_weeks_after_the_notice_oldest_first_once_a_day(
    home: Path,
) -> None:
    _noticed(home)
    _record(home, IN_W45, IN_W46, NOW)

    assert upload.claim_due_week(home, NOW) == "2026-W45"
    assert upload.claim_due_week(home, NOW + timedelta(hours=23)) is None
    assert upload.claim_due_week(home, NOW + timedelta(days=1)) == "2026-W45"


def test_claim_skips_the_notice_week_and_the_running_week(home: Path) -> None:
    _noticed(home)
    _record(home, NOW)

    assert upload.claim_due_week(home, NOW) is None


def test_a_week_is_due_only_a_full_day_after_it_ends(home: Path) -> None:
    _noticed(home)
    _record(home, IN_W45)
    w45_end = datetime(2026, 11, 9, tzinfo=UTC)

    assert upload.claim_due_week(home, w45_end + timedelta(hours=23)) is None
    assert upload.next_report(home, w45_end + timedelta(hours=23)) is None
    assert upload.claim_due_week(home, w45_end + timedelta(days=1)) == "2026-W45"


def test_claim_in_a_consent_region_waits_for_weeks_after_consent(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")
    _noticed(home)
    _record(home, IN_W45, IN_W46)
    assert upload.claim_due_week(home, NOW) is None

    upload.give_consent(home, now=IN_W45)
    assert upload.claim_due_week(home, NOW) == "2026-W46"


def test_show_and_send_use_the_same_exact_body(home: Path) -> None:
    _noticed(home)
    _record(home, IN_W45)
    week = upload.claim_due_week(home, NOW)
    shown = upload.next_report(home, NOW)
    assert shown is not None
    assert shown["week"] == week == "2026-W45"
    assert shown["commands"] == {"chat list": 1}
    assert shown["flags"] == {"--json": 1}
    assert shown["report_id"] != upload.REPORT_ID_PLACEHOLDER

    sent: list[dict[str, object]] = []

    def fake_post(body: bytes) -> int:
        sent.append(json.loads(body))
        return 204

    upload.send(home, str(week), post=fake_post)

    assert sent == [shown]
    assert upload.next_report(home, NOW) is None


def _reports_rows(home: Path) -> int:
    with contextlib.closing(SqliteTelemetry(home).connect(create=False)) as connection:
        return connection.execute("SELECT COUNT(*) FROM reports").fetchone()[0]


def test_show_is_read_only_and_marks_an_unassigned_report_id(home: Path) -> None:
    _noticed(home)
    _record(home, IN_W45)
    db = home / "telemetry.db"
    db.chmod(0o444)
    try:
        shown = upload.next_report(home, NOW)
    finally:
        db.chmod(0o600)

    assert shown is not None
    assert shown["report_id"] == upload.REPORT_ID_PLACEHOLDER == "<assigned when sent>"
    assert _reports_rows(home) == 0


def test_show_applies_the_consent_cutoff_of_the_sender(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")
    _noticed(home)
    _record(home, IN_W45, IN_W46)
    assert upload.next_report(home, NOW) is None  # no consent: nothing will be sent
    preview = upload.next_report(home, NOW, ignore_consent=True)
    assert preview is not None
    assert preview["week"] == "2026-W45"
    assert (
        upload.claim_due_week(home, NOW) is None
    )  # the sender keeps the consent cutoff

    upload.give_consent(home, now=IN_W45)
    shown = upload.next_report(home, NOW)
    assert shown is not None
    assert shown["week"] == upload.claim_due_week(home, NOW) == "2026-W46"


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE meta SET value = 'not a date' WHERE key = 'notice_seen_at'",
        "DROP TABLE counters",
    ],
)
def test_show_raises_on_unreadable_state(home: Path, damage: str) -> None:
    import sqlite3

    _noticed(home)
    _record(home, IN_W45)
    with contextlib.closing(SqliteTelemetry(home).connect(create=False)) as connection:
        connection.execute(damage)

    with pytest.raises((sqlite3.Error, ValueError)):
        upload.next_report(home, NOW)


def test_report_version_falls_back_when_musectl_is_not_installed(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from importlib import metadata

    def missing(_: str) -> str:
        raise metadata.PackageNotFoundError("musectl")

    monkeypatch.setattr(metadata, "version", missing)
    _noticed(home)
    _record(home, IN_W45)
    shown = upload.next_report(home, NOW)
    assert shown is not None
    assert shown["version"] == "unknown"


def test_next_report_is_none_when_off_or_nothing_recorded(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert upload.next_report(home, NOW) is None
    _record(home, IN_W45)
    assert upload.next_report(home, NOW) is None  # notice not shown yet
    monkeypatch.setenv("MUSECTL_TELEMETRY", "0")
    assert upload.next_report(home, NOW) is None


@pytest.mark.parametrize("status", [200, 202, 204, 302, 400, 404, 405, 413])
def test_closing_replies_mark_the_week_sent(home: Path, status: int) -> None:
    _noticed(home)
    _record(home, IN_W45, IN_W46)
    upload.send(home, str(upload.claim_due_week(home, NOW)), post=lambda _: status)

    assert upload.claim_due_week(home, NOW + timedelta(days=1)) == "2026-W46"


@pytest.mark.parametrize("status", [408, 429, 500, 503])
def test_retryable_replies_leave_the_week_for_a_later_day(
    home: Path, status: int
) -> None:
    _noticed(home)
    _record(home, IN_W45)
    upload.send(home, str(upload.claim_due_week(home, NOW)), post=lambda _: status)

    assert upload.claim_due_week(home, NOW + timedelta(days=1)) == "2026-W45"


def test_weeks_the_endpoint_would_refuse_as_too_old_are_closed_unsent(
    home: Path,
) -> None:
    _noticed(home)
    _record(home, IN_W45, IN_W46)
    later = NOW + timedelta(weeks=7)  # W45 is now 9 weeks back, W46 is 8

    assert upload.claim_due_week(home, later) == "2026-W46"
    assert upload.claim_due_week(home, later + timedelta(weeks=1, days=1)) is None


def test_gone_stops_uploads_for_good(home: Path) -> None:
    _noticed(home)
    _record(home, IN_W45)
    upload.send(home, str(upload.claim_due_week(home, NOW)), post=lambda _: 410)

    assert upload.upload_disabled_reason(home) == "stopped by the server"
    assert upload.next_report(home, NOW) is None


def test_send_never_raises_and_skips_an_unclaimed_week(home: Path) -> None:
    _noticed(home)
    _record(home, IN_W45)

    def boom(_: bytes) -> int:
        raise OSError("network down")

    upload.send(home, "2026-W45", post=boom)  # not claimed: no report row, no post
    upload.send(home, str(upload.claim_due_week(home, NOW)), post=boom)

    assert upload.claim_due_week(home, NOW + timedelta(days=1)) == "2026-W45"


def test_send_does_nothing_when_uploads_are_off(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _noticed(home)
    _record(home, IN_W45)
    week = str(upload.claim_due_week(home, NOW))
    monkeypatch.setenv("DO_NOT_TRACK", "1")

    upload.send(home, week, post=lambda _: pytest.fail("must not post"))


def test_maybe_upload_spawns_one_detached_sender(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _noticed(home)
    _record(home, IN_W45)
    calls: list[tuple[list[str], dict[str, object]]] = []
    monkeypatch.setattr(
        upload.subprocess, "Popen", lambda cmd, **kw: calls.append((cmd, kw))
    )

    assert upload.maybe_upload(home, now=NOW)
    assert not upload.maybe_upload(home, now=NOW)

    [(command, kwargs)] = calls
    assert command[1:] == ["-P", "-m", "musectl.adapters.telemetry_upload", "2026-W45"]
    env = kwargs["env"]
    assert isinstance(env, dict)
    assert env["MUSECTL_HOME"] == str(home.resolve())
    assert kwargs["stdout"] is upload.subprocess.DEVNULL


def test_maybe_upload_is_silent_when_off_or_failing(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not upload.maybe_upload(home, now=NOW)
    _noticed(home)
    _record(home, IN_W45)

    def broken(*_: object, **__: object) -> None:
        raise OSError("cannot spawn")

    monkeypatch.setattr(upload.subprocess, "Popen", broken)
    assert not upload.maybe_upload(home, now=NOW)


def test_after_command_shows_the_notice_and_never_raises(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _record(home, NOTICE_AT)
    stream = _Tty()

    upload.after_command(stream=stream)

    assert "musectl telemetry show" in stream.getvalue()


def test_main_sends_only_a_well_formed_week(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    weeks: list[str] = []
    monkeypatch.setattr(upload, "send", lambda _home, week: weeks.append(week))

    assert upload.main(["2026-W45"]) == 0
    assert upload.main(["../etc"]) == 0
    assert upload.main([]) == 0
    assert weeks == ["2026-W45"]


def test_timezone_name_prefers_tz(
    monkeypatch: pytest.MonkeyPatch, known_zones: None
) -> None:
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    assert upload.timezone_name() == "Asia/Tokyo"
    assert not upload.consent_region()


def test_timezone_name_falls_back_to_the_os(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TZ", raising=False)
    zone = upload.timezone_name()
    assert zone is None or isinstance(zone, str)


def _fake_system_zone(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    link: str | None,
    file: str | None,
) -> None:
    def readlink(path: str) -> str:
        assert path == "/etc/localtime"
        if link is None:
            raise OSError("not a symbolic link")  # a copied /etc/localtime
        return link

    timezone_file = tmp_path / "timezone"
    if file is not None:
        timezone_file.write_text(file, encoding="utf-8")
    monkeypatch.setattr(upload.sys, "platform", "linux")
    monkeypatch.setattr(upload.os, "readlink", readlink)
    monkeypatch.setattr(upload, "_TIMEZONE_FILE", timezone_file)


@pytest.mark.parametrize(
    ("link", "file", "expected"),
    [
        ("/usr/share/zoneinfo/Europe/Berlin", None, "Europe/Berlin"),
        ("../usr/share/zoneinfo/posix/Asia/Tokyo", None, "Asia/Tokyo"),
        (None, "Europe/Lisbon\n", "Europe/Lisbon"),
        ("/etc/somewhere-else", "Asia/Tokyo\n", "Asia/Tokyo"),
        (None, None, None),
    ],
)
def test_posix_zone_falls_back_to_etc_timezone(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    link: str | None,
    file: str | None,
    expected: str | None,
) -> None:
    monkeypatch.delenv("TZ", raising=False)
    _fake_system_zone(monkeypatch, tmp_path, link=link, file=file)
    assert upload.timezone_name() == expected


@pytest.mark.parametrize(
    ("tz", "expected"),
    [
        (":Europe/Berlin", "Europe/Berlin"),
        ("/usr/share/zoneinfo/Asia/Tokyo", "Asia/Tokyo"),
        (":/usr/share/zoneinfo/right/Europe/Paris", "Europe/Paris"),
        (":/etc/localtime", "Europe/Rome"),  # systemd form: the system zone
        ("/etc/localtime", "Europe/Rome"),
        ("/opt/zones/custom", None),
    ],
)
def test_timezone_name_resolves_tz_forms(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tz: str, expected: str | None
) -> None:
    monkeypatch.setenv("TZ", tz)
    _fake_system_zone(monkeypatch, tmp_path, link=None, file="Europe/Rome")
    assert upload.timezone_name() == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("", None), ("W. Europe Standard Time", "W. Europe Standard Time")],
)
def test_windows_zone_treats_an_empty_key_name_as_unknown(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: str | None
) -> None:
    fake = types.SimpleNamespace(
        HKEY_LOCAL_MACHINE=0,
        OpenKey=lambda *_: contextlib.nullcontext(),
        QueryValueEx=lambda *_: (value, 1),
    )
    monkeypatch.delenv("TZ", raising=False)
    monkeypatch.setattr(upload.sys, "platform", "win32")
    monkeypatch.setitem(upload.sys.modules, "winreg", fake)
    assert upload.timezone_name() == expected
    assert upload.consent_region()


class _Handler(BaseHTTPRequestHandler):
    received: list[tuple[str, str, bytes]] = []  # noqa: RUF012 - test capture

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        _Handler.received.append(
            (self.path, self.headers["User-Agent"], self.rfile.read(length))
        )
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/v1/report")
        else:
            self.send_response(204)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def server() -> Iterator[str]:
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_post_report_sends_json_and_does_not_follow_redirects(server: str) -> None:
    _Handler.received.clear()
    assert upload.TIMEOUT_S == 5.0

    assert upload.post_report(b'{"a": 1}', endpoint=f"{server}/v1/report") == 204
    assert upload.post_report(b"{}", endpoint=f"{server}/redirect") == 302

    paths = [path for path, _, _ in _Handler.received]
    assert paths == ["/v1/report", "/redirect"]
    assert _Handler.received[0][1].startswith("musectl/")
    assert _Handler.received[0][2] == b'{"a": 1}'


@pytest.mark.parametrize(
    "tz", ["posix/Europe/Paris", "right/Europe/Berlin", "europe/paris", "Mars/Olympus"]
)
def test_consent_region_sees_through_other_spellings(
    monkeypatch: pytest.MonkeyPatch, known_zones: None, tz: str
) -> None:
    monkeypatch.setenv("TZ", tz)
    assert upload.consent_region()


def test_known_zones_come_from_the_zone_database() -> None:
    import zoneinfo

    assert upload._known_zones() == frozenset(zoneinfo.available_timezones())


@pytest.mark.parametrize("later_tz", ["America/New_York", "Asia/Tokyo"])
def test_a_time_zone_change_after_the_notice_does_not_lift_consent(
    home: Path, monkeypatch: pytest.MonkeyPatch, later_tz: str
) -> None:
    monkeypatch.setenv("TZ", "Europe/Berlin")
    _noticed(home)
    _record(home, IN_W45, IN_W46)
    monkeypatch.setenv("TZ", later_tz)

    assert upload.upload_disabled_reason(home) == upload.CONSENT_REASON
    assert upload.claim_due_week(home, NOW) is None
    assert upload.next_report(home, NOW) is None

    assert upload.give_consent(home, now=IN_W45)
    assert upload.upload_disabled_reason(home) is None
    assert upload.claim_due_week(home, NOW) == "2026-W46"


def test_a_notice_without_a_stored_decision_requires_consent(home: Path) -> None:
    _noticed(home)
    _record(home, IN_W45)
    with contextlib.closing(SqliteTelemetry(home).connect(create=False)) as connection:
        connection.execute("DELETE FROM meta WHERE key = 'consent_required'")

    assert upload.upload_disabled_reason(home) == upload.CONSENT_REASON
    assert upload.claim_due_week(home, NOW) is None


def test_the_current_zone_also_requires_consent(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _noticed(home)  # outside the region
    _record(home, IN_W45)
    monkeypatch.setenv("TZ", "Europe/Paris")

    assert upload.upload_disabled_reason(home) == upload.CONSENT_REASON
    assert upload.claim_due_week(home, NOW) is None
