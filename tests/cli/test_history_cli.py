import sqlite3
from dataclasses import replace

import pytest

from musectl.adapters.history_sqlite import SqliteHistory
from musectl.adapters.session_store import SessionStore
from musectl.cli import Deps, run
from musectl.domain.history import RunStart
from musectl.domain.media import MediaKind
from tests.memory_history import MemoryHistory


def test_history_write_failure_refuses_before_send(deps, capsys, tmp_path):
    class BrokenHistory(MemoryHistory):
        def start(self, run):
            raise sqlite3.OperationalError("private prompt leaked")

        def finish(self, run_id, outcome):
            raise sqlite3.OperationalError("private prompt leaked")

    wired = Deps(deps.gateway, deps.lock, BrokenHistory())
    assert (
        run(
            ["voice", "tts", "prompt", "--voice", "Helio", "--out-dir", str(tmp_path)],
            wired,
        )
        == 2
    )
    assert list(tmp_path.glob("*.mp3")) == []
    assert deps.gateway.turns == []
    assert "nothing was sent" in capsys.readouterr().err


@pytest.mark.parametrize("failure", ["newer", "corrupt", "locked"])
def test_history_database_error_refuses_before_send(deps, capsys, tmp_path, failure):
    path = tmp_path / "history.db"
    blocker = None
    if failure == "newer":
        with sqlite3.connect(path) as connection:
            connection.execute("PRAGMA user_version=3")
    elif failure == "corrupt":
        path.write_bytes(b"not a sqlite database")
    else:
        store = SqliteHistory(path, "store")
        store.start(RunStart("image t2i", MediaKind.IMAGE, "seed", "cli"))
        blocker = sqlite3.connect(path)
        blocker.execute("BEGIN EXCLUSIVE")
    try:
        wired = Deps(deps.gateway, deps.lock, SqliteHistory(path, "store"))
        assert (
            run(
                [
                    "voice",
                    "tts",
                    "prompt",
                    "--voice",
                    "Helio",
                    "--out-dir",
                    str(tmp_path),
                    "--repeat",
                ],
                wired,
            )
            == 2
        )
        assert list(tmp_path.glob("*.mp3")) == []
        assert deps.gateway.turns == []
        assert "nothing was sent" in capsys.readouterr().err
    finally:
        if blocker is not None:
            blocker.close()


def test_history_clear_off_policy_clears_stored_prompts(
    monkeypatch, tmp_path, capsys, deps
):
    from musectl.domain.history import RunOutcome

    home = tmp_path / "home"
    history = SqliteHistory(home / "history.db", "store")
    run_id = history.start(RunStart("image t2i", MediaKind.IMAGE, "private", "cli"))
    history.finish(
        run_id,
        RunOutcome("ok", None, None, None, None, None, None, None, None, 0, None, None),
    )
    monkeypatch.setenv("MUSECTL_HOME", str(home))
    monkeypatch.setenv("MUSECTL_HISTORY", "off")
    assert run(["history", "clear", "--yes"], lambda: deps) == 0
    assert "Cleared 1" in capsys.readouterr().out
    with sqlite3.connect(home / "profile_default" / "history.db") as connection:
        assert connection.execute("select count(*) from runs").fetchone()[0] == 0


def _wired(monkeypatch, tmp_path, deps, value):
    """The CLI's own wiring, with the fake gateway in place of the browser."""
    from musectl.configurator import default_deps

    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MUSECTL_HISTORY", value)
    SessionStore(tmp_path / "home" / "profile_default").save({"cookies": []})
    return lambda: replace(default_deps(), gateway=deps.gateway)


def test_a_bad_history_value_refuses_a_generation_before_it_is_sent(
    monkeypatch, tmp_path, capsys, deps, gateway
):
    wired = _wired(monkeypatch, tmp_path, deps, "redact")
    argv = [
        "voice",
        "tts",
        "prompt",
        "--voice",
        "Helio",
        "--out-dir",
        str(tmp_path / "out"),
    ]

    assert run(argv, wired) == 2
    assert "MUSECTL_HISTORY" in capsys.readouterr().err
    assert gateway.turns == []
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "argv",
    [["auth", "logout", "--yes"], ["history", "clear", "--yes"], ["history", "list"]],
)
def test_a_bad_history_value_stops_every_command_but_config(
    argv, monkeypatch, tmp_path, deps, capsys
):
    assert run(argv, _wired(monkeypatch, tmp_path, deps, "redact")) == 2
    assert "shell environment" in capsys.readouterr().err
    assert run(["config", "list"], _wired(monkeypatch, tmp_path, deps, "redact")) == 0


def test_an_empty_history_value_means_unset(monkeypatch, tmp_path, deps):
    wired = _wired(monkeypatch, tmp_path, deps, "")
    argv = ["voice", "tts", "prompt", "--voice", "Helio", "--out-dir", str(tmp_path)]

    assert run(argv, wired) == 0
    home = tmp_path / "home" / "profile_default"
    assert SqliteHistory(home / "history.db", "store").runs(1, False)


def test_an_unwritable_history_refuses_before_send(deps, capsys, tmp_path):
    (tmp_path / "file").write_text("not a folder", encoding="utf-8")
    history = SqliteHistory(tmp_path / "file" / "history.db", "store")
    argv = [
        "voice",
        "tts",
        "prompt",
        "--voice",
        "Helio",
        "--out-dir",
        str(tmp_path / "out"),
        "--repeat",
    ]

    assert run(argv, Deps(deps.gateway, deps.lock, history)) == 2
    assert deps.gateway.turns == []
    assert "nothing was sent" in capsys.readouterr().err


def test_a_huge_limit_lists_everything(monkeypatch, tmp_path, capsys, deps):
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    SqliteHistory(tmp_path / "history.db", "store").start(
        RunStart("image t2i", MediaKind.IMAGE, "seed", "cli")
    )

    assert run(["history", "list", "--limit", str(10**30)], lambda: deps) == 0
    assert "image t2i" in capsys.readouterr().out


@pytest.mark.parametrize("failure", ["corrupt", "locked"])
def test_unreadable_or_locked_history_refuses_with_history_remediation(
    deps, capsys, tmp_path, failure
):
    import json

    path = tmp_path / "history.db"
    blocker = None
    if failure == "corrupt":
        path.write_bytes(b"not a sqlite database")
    else:
        store = SqliteHistory(path, "store")
        store.start(RunStart("image t2i", MediaKind.IMAGE, "seed", "cli"))
        blocker = sqlite3.connect(path)
        blocker.execute("BEGIN EXCLUSIVE")
    try:
        wired = Deps(deps.gateway, deps.lock, SqliteHistory(path, "store"))
        argv = [
            "voice",
            "tts",
            "prompt",
            "--voice",
            "Helio",
            "--out-dir",
            str(tmp_path),
            "--json",
        ]
        assert run(argv, wired) == 2
        err = json.loads(capsys.readouterr().out)["error"]
        assert err["type"].endswith("#invalid-input")
        assert "Fix the command or the script" not in err["remediation"]
        assert "no other musectl" in err["remediation"].lower()
        assert "musectl history clear" in err["remediation"]
        assert deps.gateway.turns == []
    finally:
        if blocker is not None:
            blocker.close()

    # Other invalid-input refusals keep the default remediation.
    assert run(["voice", "tts", "--json"], deps) == 2
    other = json.loads(capsys.readouterr().out)["error"]
    assert other["type"].endswith("#invalid-input")
    assert other["remediation"] == "Fix the command or the script and run it again."
