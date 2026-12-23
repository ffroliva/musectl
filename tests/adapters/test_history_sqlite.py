import os
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Literal

import pytest

from musectl.adapters import history_sqlite
from musectl.adapters.history_sqlite import SqliteHistory, history_policy
from musectl.domain.history import (
    Reference,
    RunOutcome,
    RunStart,
    completed,
    prompt_hash,
)
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem
from tests.memory_history import MemoryHistory


def _run(prompt="a prompt"):
    return RunStart("image", MediaKind.IMAGE, prompt, "cli")


def _outcome(
    status: Literal["ok", "fail"] = "ok",
    problem_type: str | None = None,
    detail: str | None = "done",
):
    return RunOutcome(
        status, problem_type, detail, "out.png", "png", 12, 3, 4, None, 1.5, 8, 7
    )


def test_start_then_finish_round_trips(tmp_path):
    store = SqliteHistory(tmp_path / "history.db", "store")
    run_id = store.start(_run())
    store.finish(run_id, _outcome())
    record = store.runs(10, False)[0]
    assert record.id == run_id
    assert record.status == "ok"
    assert record.prompt == "a prompt"
    assert record.detail == "done"


def test_redacted_stores_hash_and_type_only(tmp_path):
    store = SqliteHistory(tmp_path / "history.db", "redacted")
    run_id = store.start(_run())
    store.finish(run_id, _outcome())
    record = store.runs(10, False)[0]
    assert record.prompt is None
    assert record.prompt_sha256 == prompt_hash("a prompt")
    assert record.detail is None


def test_off_writes_no_file(tmp_path):
    path = tmp_path / "history.db"
    store = SqliteHistory(path, "off")
    assert store.start(_run()) is None
    store.finish(None, _outcome())
    assert store.runs(10, False) == []
    assert store.clear() == 0
    assert not path.exists()


def test_runs_newest_first_and_failed_filter(tmp_path):
    store = SqliteHistory(tmp_path / "history.db", "store")
    first = store.start(_run("first"))
    store.finish(first, _outcome())
    second = store.start(_run("second"))
    store.finish(second, _outcome("fail", "network"))
    assert [row.id for row in store.runs(10, False)] == [second, first]
    assert [row.id for row in store.runs(10, True)] == [second]
    assert store.clear() == 2


def test_clear_ignores_off_policy_and_deletes_prompts(tmp_path):
    path = tmp_path / "history.db"
    store = SqliteHistory(path, "store")
    store.start(_run("secret prompt"))
    assert SqliteHistory(path, "off").clear() == 1
    with sqlite3.connect(path) as connection:
        assert connection.execute("select count(*) from runs").fetchone()[0] == 0
    assert b"secret prompt" not in path.read_bytes()


def test_clear_removes_non_database_and_side_files_but_not_locked_database(tmp_path):
    path = tmp_path / "history.db"
    path.write_text("not sqlite")
    for suffix in ("-wal", "-shm"):
        (tmp_path / (path.name + suffix)).write_text("side")
    assert SqliteHistory(path, "store").clear() == 0
    assert not any(
        (tmp_path / (path.name + suffix)).exists() for suffix in ("", "-wal", "-shm")
    )

    store = SqliteHistory(path, "store")
    store.start(_run())
    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN EXCLUSIVE")
        with pytest.raises(MuseProblem):
            store.clear()
        assert path.exists()


@pytest.mark.parametrize("held", ["history.db", "history.db-journal"])
def test_clear_raises_when_damaged_database_files_cannot_be_removed(
    tmp_path, monkeypatch, held
):
    path = tmp_path / "history.db"
    path.write_text("not sqlite")
    (tmp_path / "history.db-journal").write_text("side")
    real_unlink = Path.unlink

    def fail_unlink(self, *args, **kwargs):
        if self.name == held:
            raise PermissionError("private filesystem detail")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_unlink)

    history = SqliteHistory(path, "store")
    with pytest.raises(MuseProblem) as exc:
        history.clear()

    assert exc.value.problem.type.endswith("#invalid-input")
    assert exc.value.problem.exit_code == 2
    assert "private filesystem detail" not in exc.value.problem.detail


def test_newer_schema_version_refused(tmp_path):
    path = tmp_path / "history.db"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 3")
    store = SqliteHistory(path, "store")
    with pytest.raises(MuseProblem) as exc:
        store.runs(10, False)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert "3" in exc.value.problem.detail


def test_storage_errors_reach_the_caller_so_it_can_warn(tmp_path, monkeypatch):
    store = SqliteHistory(tmp_path / "history.db", "store")

    def fail(*args, **kwargs):
        raise OSError("private filesystem detail")

    monkeypatch.setattr("pathlib.Path.mkdir", fail)
    run, outcome = _run(), _outcome()
    with pytest.raises(OSError):
        store.start(run)
    with pytest.raises(OSError):
        store.finish(1, outcome)
    with pytest.raises(MuseProblem) as exc:
        store.runs(10, False)
    assert "private filesystem detail" not in exc.value.problem.detail


def test_setup_failure_closes_connection(tmp_path, monkeypatch):
    store = SqliteHistory(tmp_path / "history.db", "store")
    connections = []
    original = sqlite3.connect

    class TrackingConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql.startswith("PRAGMA"):
                raise sqlite3.OperationalError("setup")
            return super().execute(sql, parameters)

    def connect(*args, **kwargs):
        kwargs["factory"] = TrackingConnection
        connection = original(*args, **kwargs)
        connections.append(connection)
        return connection

    monkeypatch.setattr(sqlite3, "connect", connect)
    with pytest.raises(MuseProblem):
        store.runs(10, False)
    assert connections
    with pytest.raises(sqlite3.ProgrammingError):
        connections[0].execute("select 1")


def test_malformed_timestamp_obeys_history_error_policy(tmp_path):
    store = SqliteHistory(tmp_path / "history.db", "store")
    run_id = store.start(_run())
    with sqlite3.connect(store.path) as connection:
        connection.execute(
            "UPDATE runs SET started_at='not-a-date' WHERE id=?", (run_id,)
        )
    with pytest.raises(MuseProblem):
        store.runs(10, False)


@pytest.mark.parametrize(
    ("value", "policy"), [("off", "off"), ("", "store"), ("other", "other")]
)
def test_history_policy_reads_the_environment(monkeypatch, value, policy):
    monkeypatch.setenv("MUSECTL_HISTORY", value)
    assert history_policy() == policy


def test_an_unknown_policy_is_refused_before_anything_is_written(tmp_path):
    store = SqliteHistory(tmp_path / "history.db", "other")
    for write in (store.check, lambda: store.start(_run())):
        with pytest.raises(MuseProblem, match="MUSECTL_HISTORY"):
            write()
    assert not store.path.exists()


def test_database_file_is_user_only_on_posix(tmp_path):
    path = tmp_path / "history.db"
    store = SqliteHistory(path, "store")
    store.start(_run())
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600


def test_database_is_created_user_only_before_sqlite_opens_it(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("POSIX file modes are not available")
    path = tmp_path / "history.db"
    connect = sqlite3.connect
    observed = []

    def inspect_before_connect(filename, *args, **kwargs):
        observed.append(path.exists() and path.stat().st_mode & 0o777 == 0o600)
        return connect(filename, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", inspect_before_connect)
    SqliteHistory(path, "store").start(_run())
    assert observed == [True]


def test_memory_history_uses_the_same_protocol():
    store = MemoryHistory("redacted")
    run_id = store.start(_run())
    store.finish(run_id, _outcome())
    assert store.runs(1, False)[0].prompt is None


def test_clear_truncates_wal(tmp_path):
    path = tmp_path / "history.db"
    store = SqliteHistory(path, "store")
    store.start(_run("secret prompt"))
    store.clear()
    wal = Path(str(path) + "-wal")
    assert not wal.exists() or wal.stat().st_size == 0


def test_history_policy_falls_back_to_the_config_file(monkeypatch):
    from musectl.adapters.dotenv_file import write

    monkeypatch.delenv("MUSECTL_HISTORY", raising=False)
    write(Path(os.environ["MUSECTL_HOME"]) / ".env", "MUSECTL_HISTORY", "redacted")
    assert history_policy() == "redacted"
    monkeypatch.setenv("MUSECTL_HISTORY", "off")
    assert history_policy() == "off"


# The table as 0.4.0rc1 created it, at schema version 1.
V1_COLUMNS = (
    "id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, "
    "status TEXT NOT NULL, command TEXT NOT NULL, kind TEXT NOT NULL, prompt TEXT, "
    "prompt_sha256 TEXT NOT NULL, source TEXT NOT NULL, problem_type TEXT, detail TEXT, "
    "path TEXT, format TEXT, bytes INTEGER, width INTEGER, height INTEGER, "
    "duration_seconds REAL, elapsed_seconds REAL NOT NULL DEFAULT 0, "
    "usage_before INTEGER, usage_after INTEGER"
)


def test_a_history_of_0_4_0rc1_is_migrated_and_keeps_its_rows(tmp_path):
    path = tmp_path / "history.db"
    with sqlite3.connect(path) as connection:
        connection.execute(f"CREATE TABLE runs ({V1_COLUMNS})")
        connection.execute(
            "INSERT INTO runs (started_at, finished_at, status, command, kind, prompt, "
            "prompt_sha256, source) VALUES ('2026-12-01T00:00:00+00:00', "
            "'2026-12-01T00:01:00+00:00', 'ok', 'image t2i', 'image', 'old', 'x', 'cli')"
        )
        connection.execute("PRAGMA user_version = 1")
    connection.close()
    store = SqliteHistory(path, "store")
    old = store.get(1)
    assert old is not None
    assert (old.prompt, old.options, old.references, old.sha256) == (
        "old",
        None,
        None,
        None,
    )
    new = store.start(_run("new"))
    assert [row.id for row in store.runs(10, False)] == [new, 1]
    assert SqliteHistory(path, "store").get(1) == old


def test_what_a_run_was_asked_for_round_trips(tmp_path):
    store = SqliteHistory(tmp_path / "history.db", "store")
    run = RunStart(
        "image i2i",
        MediaKind.IMAGE,
        "a prompt",
        "cli",
        "0.4.0",
        {"aspect": "16:9"},
        (Reference("b.png", "b" * 64, 2), Reference("a.png", "a" * 64, 1)),
    )
    outcome = replace(_outcome(), sha256="c" * 64, conversation="side-1")
    run_id = store.start(run)
    assert run_id is not None
    store.finish(run_id, outcome)
    assert store.get(run_id) == completed(run_id, run, outcome)
    assert store.get(run_id + 1) is None


# Starts a run, but stops just before creating the database file until a line arrives.
_FIRST_OPENER = """
import os, sys
from pathlib import Path
from musectl.adapters.history_sqlite import SqliteHistory
from musectl.domain.history import RunStart
from musectl.domain.media import MediaKind

path, real_open = Path(sys.argv[1]), os.open

def paused_open(file, *args, **kwargs):
    if Path(file) == path:
        print("ready", flush=True)
        sys.stdin.readline()
    return real_open(file, *args, **kwargs)

os.open = paused_open
SqliteHistory(path, "store").start(RunStart("image", MediaKind.IMAGE, "p", "cli"))
"""


def test_two_processes_can_use_a_new_history_at_once(tmp_path):
    path = tmp_path / "history.db"
    command = [sys.executable, "-c", _FIRST_OPENER, str(path)]
    pipe = subprocess.PIPE
    children = [
        subprocess.Popen(command, stdin=pipe, stdout=pipe, stderr=pipe, text=True)
        for _ in range(2)
    ]
    outs = [child.stdout for child in children if child.stdout]
    ins = [child.stdin for child in children if child.stdin]
    try:
        # Both have seen that the file is missing before either creates it.
        assert [out.readline() for out in outs] == ["ready\n"] * 2
        for stream in ins:
            stream.write("\n")
            stream.flush()
        errors = [child.communicate(timeout=30)[1] for child in children]
    finally:
        for child in children:
            child.kill()
    assert [child.returncode for child in children] == [0, 0], "".join(errors)
    assert len(SqliteHistory(path, "store").runs(10, False)) == 2


def test_migration_refuses_a_version_that_became_newer(tmp_path):
    connection = sqlite3.connect(tmp_path / "history.db")
    # Another musectl upgraded the file while this one waited for the write lock.
    connection.execute("PRAGMA user_version = 3")
    try:
        with pytest.raises(MuseProblem, match="newer"):
            history_sqlite._migrate(connection)
    finally:
        connection.close()
