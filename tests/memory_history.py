"""An in-process ``History`` with the same retention policy, for tests."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from musectl.application.ports import History
from musectl.domain.history import (
    PromptPolicy,
    RunOutcome,
    RunRecord,
    RunStart,
    completed,
)
from musectl.domain.media import MediaKind
from musectl.domain.problem import invalid_input, quota_exhausted

_OPEN = RunOutcome(
    "ok", None, None, None, None, None, None, None, None, 0.0, None, None
)


class MemoryHistory(History):
    """In-process implementation with the same retention policy."""

    def __init__(self, policy: PromptPolicy = "store") -> None:
        self.policy = policy
        self._records: list[RunRecord] = []
        self._started: dict[int, RunStart] = {}
        self._next_id = 1

    def check(self) -> None:
        """Every policy a test builds it with is usable."""

    def start(self, run: RunStart) -> int | None:
        if self.policy == "off":
            return None
        run_id, self._next_id = self._next_id, self._next_id + 1
        self._started[run_id] = run
        opened = completed(run_id, run, _OPEN)
        self._records.append(
            self._kept(replace(opened, status="running", finished_at=None))
        )
        return run_id

    def finish(self, run_id: int | None, outcome: RunOutcome) -> None:
        if self.policy == "off" or run_id is None:
            return
        done = self._kept(completed(run_id, self._started[run_id], outcome))
        self._records = [done if r.id == run_id else r for r in self._records]

    def _kept(self, record: RunRecord) -> RunRecord:
        if self.policy == "store":
            return record
        return replace(record, prompt=None, detail=None)

    def get(self, run_id: int) -> RunRecord | None:
        return next((r for r in self._records if r.id == run_id), None)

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

    def quota_blocked(self, kind: MediaKind) -> bool:
        if self.policy == "off":
            raise invalid_input.refused(
                f"direct {kind.value} generation requires run history, but "
                "MUSECTL_HISTORY is off; nothing was sent",
                remediation="Set MUSECTL_HISTORY to store or redacted, or use "
                "`--transport browser`.",
            )
        same_kind = {key for key, run in self._started.items() if run.kind is kind}
        for row in reversed(self._records):
            if row.problem_type == quota_exhausted.slug:
                return True
            if row.status == "ok" and row.id in same_kind:
                return False
        return False
