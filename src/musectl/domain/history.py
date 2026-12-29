"""Run history value objects and prompt hashing."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from musectl.domain.media import MediaKind

PromptPolicy = Literal["store", "redacted", "off"]
OutcomeStatus = Literal["ok", "fail", "interrupted"]
RunStatus = Literal["running"] | OutcomeStatus
RunSource = Literal["cli", "mcp"]

NOTHING_SENT: frozenset[str] = frozenset(
    {
        "invalid-input",
        "not-logged-in",
        "busy",
        "login-timeout",
        "network",
        "rate-limited",
        "page-changed",
        "protocol-changed",
        "usage-unavailable",
        "browser-unavailable",
        "spend-limit",
        "not-found",  # a --chat id that did not open
        "timings-model-download",
        "timings-unavailable",
    }
)


def prompt_hash(prompt: str) -> str:
    """Return the SHA-256 digest of a prompt's UTF-8 encoding."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Reference:
    """An input file as it was when the run was asked for."""

    name: str  # never a directory
    sha256: str
    bytes: int


@dataclass(frozen=True)
class RunStart:
    command: str
    kind: MediaKind
    prompt: str
    source: RunSource
    tool_version: str | None = None
    options: Mapping[str, object] = field(default_factory=dict)  # JSON values
    references: tuple[Reference, ...] = ()
    started_at: datetime = field(default_factory=_now)


@dataclass(frozen=True)
class RunOutcome:
    status: OutcomeStatus
    problem_type: str | None
    detail: str | None
    path: str | None
    format: str | None
    bytes: int | None
    width: int | None
    height: int | None
    duration_seconds: float | None
    elapsed_seconds: float
    usage_before: int | None
    usage_after: int | None
    sha256: str | None = None  # of the saved file
    conversation: str | None = None  # the side chat; no reply names the main chat's id
    finished_at: datetime = field(default_factory=_now)


@dataclass(frozen=True)
class RunRecord:
    id: int | None
    started_at: datetime
    finished_at: datetime | None
    status: RunStatus
    command: str
    prompt: str | None
    prompt_sha256: str
    source: str
    problem_type: str | None
    detail: str | None
    path: str | None
    format: str | None
    bytes: int | None
    width: int | None
    height: int | None
    duration_seconds: float | None
    elapsed_seconds: float
    usage_before: int | None
    usage_after: int | None
    # ``None`` in a row that an older version wrote.
    tool_version: str | None = None
    options: Mapping[str, object] | None = None
    references: tuple[Reference, ...] | None = None
    sha256: str | None = None
    conversation: str | None = None
    # The other profile of the same account that made the run; ``None`` for this profile.
    profile: str | None = None


def completed(run_id: int | None, run: RunStart, outcome: RunOutcome) -> RunRecord:
    """The record of a run that has ended; ``run_id`` is ``None`` if it is not kept."""
    return RunRecord(
        id=run_id,
        started_at=run.started_at,
        finished_at=outcome.finished_at,
        status=outcome.status,
        command=run.command,
        prompt=run.prompt,
        prompt_sha256=prompt_hash(run.prompt),
        source=run.source,
        problem_type=outcome.problem_type,
        detail=outcome.detail,
        path=outcome.path,
        format=outcome.format,
        bytes=outcome.bytes,
        width=outcome.width,
        height=outcome.height,
        duration_seconds=outcome.duration_seconds,
        elapsed_seconds=outcome.elapsed_seconds,
        usage_before=outcome.usage_before,
        usage_after=outcome.usage_after,
        tool_version=run.tool_version,
        options=run.options,
        references=run.references,
        sha256=outcome.sha256,
        conversation=outcome.conversation,
    )
