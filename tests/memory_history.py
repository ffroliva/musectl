"""An in-process ``History`` with the same retention policy, for tests."""

from __future__ import annotations

from datetime import UTC, datetime

from musectl.application.ports import History
from musectl.domain.history import (
    PromptPolicy,
    RunOutcome,
    RunRecord,
    RunStart,
    prompt_hash,
)


class MemoryHistory(History):
    """In-process implementation with the same retention policy."""

    def __init__(self, policy: PromptPolicy = "store") -> None:
        self.policy = policy
        self._records: list[RunRecord] = []
        self._next_id = 1

    def check(self) -> None:
        """Every policy a test builds it with is usable."""

    def start(self, run: RunStart) -> int | None:
        if self.policy == "off":
            return None
        now = datetime.now(UTC)
        record = RunRecord(
            self._next_id,
            now,
            None,
            "running",
            run.command,
            run.prompt if self.policy == "store" else None,
            prompt_hash(run.prompt),
            run.source,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            0.0,
            None,
            None,
        )
        self._next_id += 1
        self._records.append(record)
        return record.id

    def finish(self, run_id: int | None, outcome: RunOutcome) -> None:
        if self.policy == "off" or run_id is None:
            return
        for index, record in enumerate(self._records):
            if record.id == run_id:
                self._records[index] = RunRecord(
                    record.id,
                    record.started_at,
                    datetime.now(UTC),
                    outcome.status,
                    record.command,
                    record.prompt,
                    record.prompt_sha256,
                    record.source,
                    outcome.problem_type,
                    outcome.detail if self.policy == "store" else None,
                    outcome.path,
                    outcome.format,
                    outcome.bytes,
                    outcome.width,
                    outcome.height,
                    outcome.duration_seconds,
                    outcome.elapsed_seconds,
                    outcome.usage_before,
                    outcome.usage_after,
                )
                return

    def runs(self, limit: int, failed_only: bool) -> list[RunRecord]:
        rows = [
            row
            for row in reversed(self._records)
            if not failed_only or row.status in ("fail", "interrupted")
        ]
        return rows[: max(0, limit)]

    def recent(self, ended_since: datetime, open_since: datetime) -> list[RunRecord]:
        return [
            row
            for row in reversed(self._records)
            if (row.finished_at or row.started_at)
            >= (ended_since if row.finished_at else open_since)
        ]

    def clear(self) -> int:
        count = len(self._records)
        self._records.clear()
        return count
