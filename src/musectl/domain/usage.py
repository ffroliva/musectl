"""Muse plan usage and additional-token balance, as the Settings page reports it.

Source: the Next.js server action behind Settings > General > Usage. Its
response is React Server Components text, one ``<id>:<json>`` record per line;
the record carrying ``subscription`` holds the numbers (see OKF-006).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from musectl.domain.problem import usage_unavailable


def percent(value: int | None) -> str:
    """A usage reading as printed; ``unknown`` if it could not be read."""
    return "unknown" if value is None else f"{value}%"


@dataclass(frozen=True)
class Usage:
    plan: str
    percent_used: int
    resets_at: datetime
    quota_status: str
    # Muse's own wording, e.g. "0% used (1B tokens left)". The raw balance uses
    # a different, undocumented unit, so the label is the figure to show.
    topup_label: str | None
    topup_balance: int | None
    topup_total: int | None

    @property
    def exhausted(self) -> bool:
        """Both: at 100 % a top-up balance keeps the status "SUFFICIENT" (OKF-008)."""
        status = self.quota_status  # none reported says nothing
        return bool(status) and status != "SUFFICIENT" and self.percent_used >= 100

    @property
    def used_up_detail(self) -> str:
        return (
            f"{self.percent_used}% of the weekly quota used, status {self.quota_status}; "
            f"resets {self.resets_at.isoformat()}"
        )


def parse_usage(payload: str) -> Usage:
    sub = _find_subscription(payload)
    try:
        return _usage(sub)
    except (LookupError, TypeError, ValueError, OverflowError, OSError):
        raise usage_unavailable(
            "the Settings response had a subscription of another shape"
        ) from None


def _usage(sub: Any) -> Usage:
    usage = sub["usage"]
    return Usage(
        plan=sub["tier"]["name"],
        percent_used=usage["percentUsed"],
        resets_at=datetime.fromtimestamp(usage["resetsAt"], tz=UTC),
        quota_status=usage["quotaStatus"],
        topup_label=sub.get("topupRowValueLabel"),
        topup_balance=sub.get("topupBalance"),
        topup_total=sub.get("topupTotal"),
    )


def _find_subscription(payload: str) -> dict:
    for line in payload.splitlines():
        _, _, body = line.partition(":")
        try:
            record = json.loads(body)
        except json.JSONDecodeError:
            continue
        if (
            isinstance(record, dict)
            and record.get("success")
            and "subscription" in record
        ):
            return record["subscription"]
    raise usage_unavailable("the Settings response had no subscription record")
