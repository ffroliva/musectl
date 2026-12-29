"""SQLite and in-process implementations of run history."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import astuple, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from musectl.application.ports import History, Lock
from musectl.domain.history import (
    Reference,
    RunOutcome,
    RunRecord,
    RunStart,
    RunStatus,
    prompt_hash,
)
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem, invalid_input, quota_exhausted
from musectl.domain.settings import SETTINGS

_SCHEMA = """CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    command TEXT NOT NULL,
    kind TEXT NOT NULL,
    prompt TEXT,
    prompt_sha256 TEXT NOT NULL,
    source TEXT NOT NULL,
    problem_type TEXT,
    detail TEXT,
    path TEXT,
    format TEXT,
    bytes INTEGER,
    width INTEGER,
    height INTEGER,
    duration_seconds REAL,
    elapsed_seconds REAL NOT NULL DEFAULT 0,
    usage_before INTEGER,
    usage_after INTEGER
)"""
VERSION = 2
# What version 2 added for the generation record; NULL in the rows from before it.
_ADDED = ("tool_version", "options", "input_files", "sha256", "conversation")


_SELECT = (
    "SELECT id, started_at, finished_at, status, command, prompt, prompt_sha256, source, "
    "problem_type, detail, path, format, bytes, width, height, duration_seconds, "
    "elapsed_seconds, usage_before, usage_after, tool_version, options, input_files, "
    "sha256, conversation FROM runs "
)


def _interrupt(connection: sqlite3.Connection, last_id: int) -> None:
    """Close the open rows up to ``last_id``, whose runs are known to be dead.

    ``elapsed_seconds`` stays 0: ``finished_at`` is when the row was closed, not when
    the run ended.
    """
    connection.execute(
        "UPDATE runs SET status='interrupted', problem_type='interrupted', finished_at=? "
        "WHERE status='running' AND id <= ?",
        (datetime.now(UTC).isoformat(), last_id),
    )


def _record(row: tuple[Any, ...]) -> RunRecord:
    started = datetime.fromisoformat(str(row[1]))
    finished = datetime.fromisoformat(str(row[2])) if row[2] is not None else None
    return RunRecord(
        int(row[0]),
        started,
        finished,
        cast(RunStatus, row[3]),
        str(row[4]),
        None if row[5] is None else str(row[5]),
        str(row[6]),
        str(row[7]),
        None if row[8] is None else str(row[8]),
        None if row[9] is None else str(row[9]),
        None if row[10] is None else str(row[10]),
        None if row[11] is None else str(row[11]),
        None if row[12] is None else int(row[12]),
        None if row[13] is None else int(row[13]),
        None if row[14] is None else int(row[14]),
        None if row[15] is None else float(row[15]),
        float(row[16]),
        None if row[17] is None else int(row[17]),
        None if row[18] is None else int(row[18]),
        None if row[19] is None else str(row[19]),
        None if row[20] is None else dict(json.loads(row[20])),
        None
        if row[21] is None
        else tuple(Reference(*item) for item in json.loads(row[21])),
        None if row[22] is None else str(row[22]),
        None if row[23] is None else str(row[23]),
    )


def _migrate(connection: sqlite3.Connection) -> None:
    """Bring the database to ``VERSION``, or refuse a newer one, in one transaction."""
    connection.execute("BEGIN IMMEDIATE")
    # Read again: another process may have migrated it while this one waited.
    version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    if version > VERSION:
        raise invalid_input.refused(
            f"history database schema version {version} is newer than "
            f"supported version {VERSION}",
            remediation="Upgrade musectl: a newer version wrote the history.",
        )
    if version == 0:
        connection.execute(_SCHEMA)
    if version < VERSION:
        for column in _ADDED:
            connection.execute(f"ALTER TABLE runs ADD COLUMN {column} TEXT")
        connection.execute(f"PRAGMA user_version = {VERSION}")
    connection.commit()


class SqliteHistory(History):
    def __init__(
        self, path: Path, policy: str, run_lock: Callable[[], Lock] | None = None
    ) -> None:
        """``run_lock`` is the lock every run of this history holds until it ends.

        The system frees it when the process dies, so whoever holds it knows that no
        ``running`` row is alive.
        """
        self.path = path
        self._run_lock = run_lock
        self.policy = policy  # checked only before writing: reading needs no policy

    def check(self) -> None:
        if self.policy not in ("store", "redacted", "off"):
            raise invalid_input("MUSECTL_HISTORY must be store, redacted, or off")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection: sqlite3.Connection | None = None
        try:
            self._prepare()
            connection = sqlite3.connect(self._database, timeout=2.0, uri=True)
            connection.execute("PRAGMA busy_timeout = 2000")
            if os.name == "posix":
                os.chmod(self.path, 0o600)
            connection.execute("PRAGMA secure_delete = ON")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version != VERSION:  # decided again, inside a write transaction
                _migrate(connection)
            with connection:
                yield connection
        except (ValueError, TypeError):
            raise invalid_input.refused("history database could not be used") from None
        finally:
            if connection is not None:
                connection.close()

    @property
    def _database(self) -> str:
        # SQLite never creates the file: `_prepare` does, private to the user.
        return f"{self.path.absolute().as_uri()}?mode=rw"

    def _prepare(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self.path.exists():
            with suppress(FileExistsError):  # another process created it, 0600
                descriptor = os.open(
                    self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
                )
                os.close(descriptor)

    def start(self, run: RunStart) -> int | None:
        self.check()
        if self.policy == "off":
            return None
        prompt = run.prompt if self.policy == "store" else None
        with self._connect() as connection:
            if self._run_lock is not None:  # this run holds it, so the others are dead
                _interrupt(connection, 2**63 - 1)
            cursor = connection.execute(
                "INSERT INTO runs (started_at, status, command, kind, prompt, prompt_sha256, "
                "source, tool_version, options, input_files) "
                "VALUES (?, 'running', ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run.started_at.isoformat(),
                    run.command,
                    run.kind.value,
                    prompt,
                    prompt_hash(run.prompt),
                    run.source,
                    run.tool_version,
                    json.dumps(dict(run.options)),
                    json.dumps([astuple(item) for item in run.references]),
                ),
            )
            return int(cursor.lastrowid or 0)

    def finish(self, run_id: int | None, outcome: RunOutcome) -> None:
        if self.policy == "off" or run_id is None:
            return
        detail = outcome.detail if self.policy == "store" else None
        with self._connect() as connection:
            connection.execute(
                "UPDATE runs SET finished_at=?, status=?, problem_type=?, detail=?, path=?, format=?, "
                "bytes=?, width=?, height=?, duration_seconds=?, elapsed_seconds=?, usage_before=?, usage_after=?, "
                "sha256=?, conversation=? WHERE id=?",
                (
                    outcome.finished_at.isoformat(),
                    outcome.status,
                    outcome.problem_type,
                    detail,
                    outcome.path,
                    outcome.format,
                    outcome.bytes,
                    outcome.width,
                    outcome.height,
                    outcome.duration_seconds,
                    outcome.elapsed_seconds,
                    outcome.usage_before,
                    outcome.usage_after,
                    outcome.sha256,
                    outcome.conversation,
                    run_id,
                ),
            )

    def runs(self, limit: int, failed_only: bool) -> list[RunRecord]:
        where = "WHERE status IN ('fail', 'interrupted') " if failed_only else ""
        return self._read(
            f"{where}ORDER BY id DESC LIMIT ?", (min(max(0, limit), 2**63 - 1),)
        )

    def get(self, run_id: int) -> RunRecord | None:
        found = self._read("WHERE id = ?", (run_id,))
        return found[0] if found else None

    def _read(
        self, where: str, values: tuple[object, ...], *, settle: bool = True
    ) -> list[RunRecord]:
        if self.policy == "off":
            return []
        if settle:
            self._settle()
        try:
            with self._connect() as connection:
                rows = connection.execute(_SELECT + where, values).fetchall()
                return [_record(row) for row in rows]
        except (OSError, OverflowError, sqlite3.Error, ValueError, TypeError):
            raise invalid_input.refused(
                "history database could not be read",
                remediation="Run the command again when no other musectl runs, "
                "or see `musectl history clear`.",
            ) from None

    def _settle(self) -> None:
        """Close the rows of dead runs. The rows can be listed even if this fails."""
        if self._run_lock is None:
            return
        try:
            with self._connect() as connection:
                query = "SELECT MAX(id) FROM runs WHERE status='running'"
                last_id = connection.execute(query).fetchone()[0]
            if last_id is None:
                return
            # Held for an instant only, or a generation that starts now would be refused:
            # a free lock proves that the runs which wrote these rows are gone.
            with self._run_lock():
                pass
            with self._connect() as connection:
                _interrupt(connection, last_id)
        except (
            MuseProblem,
            OSError,
            sqlite3.Error,
        ):  # `busy` means that a run is alive
            return

    def recent(self, ended_since: datetime, open_since: datetime) -> list[RunRecord]:
        return self._read(
            # An interrupted row without a duration was closed by a reader.
            "WHERE CASE WHEN finished_at IS NULL "
            "OR (status = 'interrupted' AND elapsed_seconds = 0) "
            "THEN started_at >= ?2 ELSE finished_at >= ?1 END ORDER BY id DESC",
            (
                ended_since.astimezone(UTC).isoformat(),
                open_since.astimezone(UTC).isoformat(),
            ),
            settle=False,
        )

    def quota_blocked(self, kind: MediaKind) -> bool:
        """Whether this profile's latest quota failure has no later success of ``kind``.

        Profile-local guard only; makes no claim about current server quota.
        Refuses ``off`` policy via ``invalid_input`` before reading storage.
        """
        self.check()
        if self.policy == "off":
            raise invalid_input.refused(
                f"direct {kind.value} generation requires run history, but "
                "MUSECTL_HISTORY is off; nothing was sent",
                remediation="Set MUSECTL_HISTORY to store or redacted, or use "
                "`--transport browser`.",
            )
        rows = self._read(
            "WHERE problem_type = ? OR (status = 'ok' AND kind = ?) "
            "ORDER BY id DESC LIMIT 1",
            (quota_exhausted.slug, kind.value),
            settle=False,
        )
        return bool(rows and rows[0].problem_type == quota_exhausted.slug)

    def clear(self) -> int:
        if self.policy == "off" and not self.path.exists():
            return 0
        try:
            with self._connect() as connection:
                cursor = connection.execute("DELETE FROM runs")
                count = cursor.rowcount
            with self._connect() as connection:
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            return count
        except (MuseProblem, OSError, sqlite3.Error, ValueError, TypeError) as error:
            if isinstance(error, sqlite3.DatabaseError) and any(
                marker in str(error).lower()
                for marker in ("not a database", "malformed", "disk image")
            ):
                self._remove_database_files()
                return 0
            if isinstance(error, MuseProblem):
                raise
            raise invalid_input("history database could not be cleared") from None

    def _remove_database_files(self) -> None:
        failed = False
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                Path(str(self.path) + suffix).unlink(missing_ok=True)
            except OSError:
                failed = True
        if failed:
            raise invalid_input("history database could not be cleared") from None


class _OtherProfile(SqliteHistory):
    """The history of another profile: read, and never created."""

    def _prepare(self) -> None:
        """A concurrent sign-out must not be undone by a new file."""


class AccountHistory(SqliteHistory):
    """A profile's history whose ``recent`` runs include every profile that may share the account."""

    def __init__(
        self,
        path: Path,
        policy: str,
        run_lock: Callable[[], Lock] | None,
        others: Callable[[], Mapping[str, Path]],
    ) -> None:
        """``others`` maps each other profile that may hold the account to its database.

        It is asked at every read: a profile can sign in while this process runs.
        """
        super().__init__(path, policy, run_lock)
        self._others = others

    def recent(self, ended_since: datetime, open_since: datetime) -> list[RunRecord]:
        rows = super().recent(ended_since, open_since)
        for name, path in self._others().items():
            if not path.exists():
                continue
            try:
                found = _OtherProfile(path, self.policy).recent(ended_since, open_since)
            except MuseProblem as error:
                if not path.exists():  # signed out meanwhile
                    continue
                raise invalid_input.refused(
                    f"the history of profile {name}, which holds or may hold the same Muse account, "
                    f"stopped this run: {error.problem.detail}",
                    remediation="Run the command again when no other musectl runs, "
                    "upgrade musectl if a newer version wrote that history, or see "
                    f"`musectl history clear --profile {name}`.",
                ) from None
            rows += [replace(row, profile=name) for row in found]
        return rows


def history_policy() -> str:
    """``MUSECTL_HISTORY`` from the environment or a ``.env`` file, else ``store``."""
    from musectl.adapters.config_store import resolve

    return resolve("MUSECTL_HISTORY") or SETTINGS["MUSECTL_HISTORY"].default or "store"
