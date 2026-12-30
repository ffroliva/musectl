"""What Muse keeps for the account. ``None`` means that Muse did not say."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from musectl.domain.problem import invalid_input


@dataclass(frozen=True)
class ItemId:
    """An id a person typed, checked before it becomes part of a request."""

    value: str

    @classmethod
    def parse(cls, text: str) -> ItemId:
        # Only printable text: no control or bidi character and no lone surrogate.
        if (
            not text.strip()
            or not text.isprintable()
            or "/" in text
            or ".." in text
            or text == "."
        ):
            raise invalid_input(
                "an id must be printable text without '/' or '..', and not empty"
            )
        return cls(text)


@dataclass(frozen=True)
class Approval:
    """A request of Muse that waits for the user."""

    id: str
    title: str | None
    question: str | None
    why: str | None
    requested_at: datetime | None
    expires_at: datetime | None


@dataclass(frozen=True)
class Approvals:
    items: tuple[Approval, ...]
    expired: int
    unknown: tuple[str, ...]  # the statuses of the requests left out for them


@dataclass(frozen=True)
class Goal:
    id: str
    title: str | None
    status: str | None
    summary: str | None
    description: str | None
    last_activity_at: str | None  # as Muse writes it


@dataclass(frozen=True)
class Goals:
    items: tuple[Goal, ...]
    truncated: bool | None  # whether Muse holds more than ``items``


@dataclass(frozen=True)
class Cadence:
    """When a task runs; a kind other than these two has neither value."""

    kind: str
    interval_seconds: int | None  # kind "interval"
    time: str | None  # kind "daily"


@dataclass(frozen=True)
class Task:
    id: str
    title: str | None
    mode: str | None
    enabled: bool | None
    pausable: bool | None
    schedule_key: str | None
    cadence: Cadence | None
    timezone: str | None
    next_run_at: datetime | None


@dataclass(frozen=True)
class TaskRun:
    id: str
    task_id: str | None
    status: str | None
    trigger_reason: str | None
    scheduled_for: datetime | None
    result_summary: str | None
    error_text: str | None


@dataclass(frozen=True)
class Connector:
    id: str
    name: str | None
    state: str | None
    needs_reauth: bool | None
    supports_multiple_accounts: bool | None
    is_custom: bool | None
    management_kind: str | None
    description: str | None


@dataclass(frozen=True)
class ConnectorAccount:
    id: str
    name: str | None
    connected: bool | None
    needs_reauth: bool | None


@dataclass(frozen=True)
class ConnectorDetails:
    connector: Connector
    # ``None``: the connector holds a single account, or the list could not be read.
    accounts: tuple[ConnectorAccount, ...] | None
    accounts_unreadable: bool = False
