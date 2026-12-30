"""The spend guards of one Muse account that is signed in under two profiles."""

from __future__ import annotations

import asyncio
import shutil
import sqlite3
from contextlib import AbstractContextManager, closing, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from mcp import Client

from musectl import configurator
from musectl.adapters.history_sqlite import VERSION, SqliteHistory
from musectl.adapters.profiles import profile_dir
from musectl.adapters.session_store import SessionStore
from musectl.application.ports import History
from musectl.cli import Deps, run
from musectl.domain.history import RunOutcome, RunStart
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem, NotSent
from musectl.domain.profile import account_fingerprint
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway

ACCOUNT = account_fingerprint("one-account")
OTHER_ACCOUNT = account_fingerprint("another-account")
TEXT = "Hello from two profiles."
DB = "history.db"


def _profile(name: str, account: str | None = ACCOUNT) -> Path:
    folder = profile_dir(configurator.home(), name)
    SessionStore(folder).save({"cookies": []})
    if account:
        (folder / "account").write_text(account, encoding="utf-8")
    return folder


def _sent(folder: Path, status: str = "fail", command: str = "voice tts") -> int:
    """A run of ``folder`` that ended now and may have reached the chat."""
    history = SqliteHistory(folder / DB, "store")
    run_id = history.start(RunStart(command, MediaKind.AUDIO, TEXT, "cli"))
    problem = "generation-timeout" if status == "fail" else None
    path = "saved.mp3" if status == "ok" else None
    history.finish(
        run_id,
        RunOutcome(
            "ok" if status == "ok" else "fail",
            problem,
            None,
            path,
            None,
            None,
            None,
            None,
            None,
            1.0,
            None,
            None,
        ),
    )
    assert run_id is not None
    return run_id


def _home_history() -> History:
    """The history that a command in the profile ``home`` gets."""
    configurator.use_profile("home")
    return configurator.default_deps().history


def _recent(history: History) -> list[tuple[str | None, str]]:
    since = datetime.now(UTC) - timedelta(minutes=15)
    return [(row.profile, row.command) for row in history.recent(since, since)]


def _speak(gateway: FakeGateway, out: Path, *options: str) -> int:
    deps = Deps(gateway, nullcontext, _home_history())
    argv = [
        "voice",
        "tts",
        TEXT,
        "--voice",
        "Helio",
        "--out-dir",
        str(out),
        "--profile",
        "home",
    ]
    return run([*argv, *options], deps)


def _call(gateway: FakeGateway, root: Path) -> str | None:
    """The problem slug of one MCP generation in the profile ``home``."""
    deps = Deps(gateway, nullcontext, _home_history())

    async def go() -> str | None:
        async with Client(build_server(McpSettings(root, False, 10), deps)) as client:
            result = await client.call_tool(
                "musectl_voice_tts", {"text": TEXT, "voice": "Helio"}
            )
            assert result.structured_content
            error = result.structured_content.get("error")
            return None if error is None else error["type"].rsplit("#", 1)[-1]

    return asyncio.run(go())


def test_recent_runs_leave_out_only_a_profile_known_to_hold_another_account() -> None:
    _profile("home")
    _sent(_profile("work"))
    _sent(_profile("friend", OTHER_ACCOUNT))
    _sent(_profile("unknown", None))
    history = _home_history()

    assert sorted(_recent(history)) == [
        ("unknown", "voice tts"),
        ("work", "voice tts"),
    ]
    assert history.runs(10, False) == []


def test_a_profile_signed_in_while_the_process_runs_counts() -> None:
    _profile("home")
    history = _home_history()
    assert _recent(history) == []
    _sent(_profile("work"))
    assert _recent(history) == [("work", "voice tts")]


def test_a_profile_without_a_known_account_counts_the_runs_of_every_profile() -> None:
    """A sign-in whose account could not be read must not lift the limits."""
    _profile("home", None)
    _sent(_profile("work"))
    _sent(_profile("other", None))
    assert sorted(_recent(_home_history())) == [
        ("other", "voice tts"),
        ("work", "voice tts"),
    ]


def _lock(name: str) -> AbstractContextManager[object]:
    configurator.use_profile(name)
    return configurator.default_deps().lock()


@pytest.mark.parametrize(
    ("running", "started", "both"),
    [
        (None, ACCOUNT, False),
        (ACCOUNT, None, False),
        (None, None, False),
        (ACCOUNT, OTHER_ACCOUNT, True),
    ],
)
def test_two_profiles_generate_together_only_with_accounts_known_to_differ(
    running: str | None, started: str | None, both: bool
) -> None:
    _profile("one", running)
    _profile("two", started)
    first, second = _lock("one"), _lock("two")
    with first:
        if both:
            with second:
                pass
        else:
            with pytest.raises(MuseProblem) as exc, second:
                pass
            assert exc.value.problem.exit_code == 11
    with _lock("two"):  # every lock is free again
        pass


def test_a_profile_signed_out_before_its_lock_is_taken_does_not_come_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _profile("home", None)
    folder = _profile("work", None)
    found = configurator._may_share_account

    def signed_out_meanwhile(asking: Path) -> dict[str, Path]:
        others = found(asking)
        shutil.rmtree(folder)
        return others

    monkeypatch.setattr(configurator, "_may_share_account", signed_out_meanwhile)
    with _lock("home"):
        pass
    assert not folder.exists()


def test_an_uncertain_run_of_another_profile_is_refused_and_named(
    gateway: FakeGateway, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _profile("home")
    run_id = _sent(_profile("work"))

    assert _speak(gateway, tmp_path) == 2
    err = capsys.readouterr().err
    assert f"musectl history show {run_id} --profile work" in err
    assert gateway.turns == []
    # The command that the refusal names finds the run.
    configurator.use_profile("work")
    deps = configurator.default_deps()
    assert run(["history", "show", str(run_id), "--profile", "work"], deps) == 0

    assert _speak(gateway, tmp_path, "--repeat") == 0


def test_the_cap_counts_the_runs_of_every_profile(
    gateway: FakeGateway,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _profile("home")
    _sent(_profile("work"), "ok")
    monkeypatch.setenv("MUSECTL_MAX_GENERATIONS", "1")

    assert _speak(gateway, tmp_path) == 2
    err = capsys.readouterr().err
    assert "spend-limit" in err
    assert "runs of this account and of profile work may have been sent" in err
    assert _call(gateway, tmp_path / "root") == "spend-limit"
    assert gateway.turns == []


@pytest.mark.parametrize(
    ("status", "slug"), [("fail", "duplicate-prompt"), ("ok", None)]
)
def test_a_tool_is_refused_for_an_uncertain_run_of_another_profile_only(
    gateway: FakeGateway, tmp_path: Path, status: str, slug: str | None
) -> None:
    _profile("home")
    _sent(_profile("work"), status)
    assert _call(gateway, tmp_path / "root") == slug
    assert len(gateway.turns) == (1 if slug is None else 0)


def test_a_missing_history_of_another_profile_is_not_created() -> None:
    _profile("home")
    work = _profile("work")
    assert _recent(_home_history()) == []
    assert not (work / DB).exists()


def test_an_empty_history_file_of_another_profile_has_no_runs() -> None:
    _profile("home")
    (_profile("work") / DB).touch()
    assert _recent(_home_history()) == []


@pytest.mark.parametrize("damage", ["newer", "corrupt", "locked"])
def test_an_unreadable_history_of_another_profile_stops_the_run_and_is_named(
    gateway: FakeGateway,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    damage: str,
) -> None:
    _profile("home")
    work = _profile("work")
    _sent(work)
    if damage == "corrupt":
        (work / DB).write_bytes(b"not a database" * 100)
    with closing(sqlite3.connect(work / DB, isolation_level=None)) as other:
        if damage == "newer":
            other.execute(f"PRAGMA user_version = {VERSION + 1}")
        if damage == "locked":
            other.execute("BEGIN EXCLUSIVE")
        assert _speak(gateway, tmp_path) == 2
    err = capsys.readouterr().err
    assert "profile work" in err
    assert ("is newer than" in err) is (damage == "newer")
    assert gateway.turns == []


def test_an_unreadable_history_of_another_profile_is_marked_as_nothing_sent() -> None:
    _profile("home")
    (_profile("work") / DB).write_bytes(b"not a database" * 100)
    history = _home_history()
    with pytest.raises(NotSent):
        _recent(history)
