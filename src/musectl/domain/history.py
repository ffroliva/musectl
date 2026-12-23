"""Run history value objects and prompt hashing."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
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
        "usage-unavailable",
        "browser-unavailable",
        "spend-limit",
        "not-found",  # a --chat id that did not open
    }
)


def prompt_hash(prompt: str) -> str:
    """Return the SHA-256 digest of a prompt's UTF-8 encoding."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RunStart:
    command: str
    kind: MediaKind
    prompt: str
    source: RunSource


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


@dataclass(frozen=True)
class RunRecord:
    id: int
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
