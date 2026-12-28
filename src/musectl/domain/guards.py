"""Spend and duplicate-submission guard rules (pure domain, no I/O)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from musectl.domain.history import NOTHING_SENT, Reference, RunRecord, prompt_hash
from musectl.domain.problem import (
    NotSent,
    duplicate_prompt,
    invalid_input,
    spend_limit,
)

DUPLICATE_WINDOW_S = 900
# The longest result deadline (video). A run with no recorded end, left by a killed
# process, blocks for at most this plus the window.
LONGEST_DEADLINE_S = 1200
SPEND_CAP_WINDOW_S = 24 * 60 * 60
_MAX_GENERATIONS_DIGITS = 9

_BOOL_TRUE = frozenset({"true", "1", "yes"})
_BOOL_FALSE = frozenset({"false", "0", "no"})


@dataclass(frozen=True)
class SpendGuard:
    """Guard settings for one generation."""

    no_spend: bool = False
    max_generations: int | None = None
    repeat: bool = False
    agent: bool = False  # an agent reads the refusals: none says how to lift a limit


def no_spend_invalid_reason(value: str) -> str | None:
    if value.lower() in _BOOL_TRUE or value.lower() in _BOOL_FALSE:
        return None
    return "must be one of true, false, 1, 0, yes, no"


def max_generations_invalid_reason(value: str) -> str | None:
    if (
        value.isascii()
        and value.isdigit()
        and len(value) <= _MAX_GENERATIONS_DIGITS
        and int(value) >= 1
    ):
        return None
    return "must be a positive integer of at most 9 digits"


def parse_no_spend(value: str | None) -> bool:
    if not value:
        return False
    reason = no_spend_invalid_reason(value)
    if reason is not None:
        raise invalid_input.not_sent(
            f"invalid value for MUSECTL_NO_SPEND: {reason}, not {value!r}"
        )
    return value.lower() in _BOOL_TRUE


def parse_max_generations(value: str | None) -> int | None:
    if not value:
        return None
    reason = max_generations_invalid_reason(value)
    if reason is not None:
        raise invalid_input.not_sent(
            f"invalid value for MUSECTL_MAX_GENERATIONS: {reason}, not {value!r}"
        )
    return int(value)


def may_have_been_sent(row: RunRecord) -> bool:
    """True unless the run failed with a problem marked as nothing sent."""
    return not (row.status == "fail" and row.problem_type in NOTHING_SENT)


def is_uncertain_outcome(row: RunRecord) -> bool:
    """True when the prompt may have been sent and no file was saved."""
    return row.status != "ok" and row.path is None and may_have_been_sent(row)


def duplicate_window(now: datetime) -> tuple[datetime, datetime]:
    """``(ended_since, open_since)`` cutoffs for the duplicate window."""
    cutoff = now - timedelta(seconds=DUPLICATE_WINDOW_S)
    return cutoff, cutoff - timedelta(seconds=LONGEST_DEADLINE_S)


def cap_window(now: datetime) -> datetime:
    """Cutoff for the 24-hour spend cap."""
    return now - timedelta(seconds=SPEND_CAP_WINDOW_S)


_ASK_ABOUT_LIMIT = (
    "Do not try again. Tell the person that their own setting stops this generation; "
    "only they may change it."
)


def check_pre_lock(guard: SpendGuard, *, history_off: bool) -> None:
    """Checks that need neither the lock nor history reads."""
    if guard.no_spend:
        problem = spend_limit("MUSECTL_NO_SPEND is set; nothing was sent").problem
        raise NotSent(
            replace(
                problem,
                title="Generation limit reached",
                remediation=_ASK_ABOUT_LIMIT
                if guard.agent
                else "Unset MUSECTL_NO_SPEND or set it to false to allow generation.",
            )
        )
    if guard.max_generations is not None and history_off:
        detail = (
            "MUSECTL_MAX_GENERATIONS requires run history, but MUSECTL_HISTORY is off"
        )
        if guard.agent:
            problem = invalid_input(detail).problem
            raise NotSent(replace(problem, remediation=_ASK_ABOUT_LIMIT))
        raise invalid_input.not_sent(
            f"{detail}; set MUSECTL_HISTORY to store or redacted, "
            "or unset MUSECTL_MAX_GENERATIONS"
        )


def _kind(command: str) -> str:
    """The media a command makes: ``video t2v`` and ``video r2v`` spend on the same thing."""
    return command.partition(" ")[0]


def _matches_duplicate(
    row: RunRecord,
    command: str,
    prompt: str,
    prompt_digest: str,
    ref_hashes: tuple[str, ...],
) -> bool:
    if row.prompt_sha256 != prompt_digest or _kind(row.command) != _kind(command):
        return False
    if not is_uncertain_outcome(row):
        return False
    if prompt.strip():
        return True
    row_hashes = tuple(ref.sha256 for ref in row.references or ())
    return not row_hashes or row_hashes == ref_hashes


def _of_profile(row: RunRecord) -> str:
    return "" if row.profile is None else f" --profile {row.profile}"


def check_duplicate(
    rows: Iterable[RunRecord],
    command: str,
    prompt: str,
    references: tuple[Reference, ...] = (),
    *,
    agent: bool = False,
) -> None:
    """Refuse when an uncertain run of the same media and prompt is in ``rows``."""
    digest = prompt_hash(prompt)
    ref_hashes = tuple(ref.sha256 for ref in references)
    for row in rows:
        if _matches_duplicate(row, command, prompt, digest, ref_hashes):
            advice = (
                "check the chat and the history with the person before continuing"
                if agent
                else f"check `musectl history show {row.id}{_of_profile(row)}` "
                "or pass --repeat to send anyway"
            )
            raise duplicate_prompt.not_sent(
                f"run {row.id}{_of_profile(row)} for this prompt may already be in the "
                f"muse.ai chat; {advice}"
            )


def check_spend_cap(
    rows: Iterable[RunRecord], cap: int, *, agent: bool = False
) -> None:
    """Refuse when at least ``cap`` runs in ``rows`` may have been sent."""
    count = sum(1 for row in rows if may_have_been_sent(row))
    if count < cap:
        return
    problem = spend_limit(
        f"reached MUSECTL_MAX_GENERATIONS ({cap}) in the last 24 hours "
        f"({count} runs of this account may have been sent); nothing was sent"
    ).problem
    raise NotSent(
        replace(
            problem,
            title="Generation limit reached",
            remediation=_ASK_ABOUT_LIMIT
            if agent
            else "Wait for earlier runs to leave the 24-hour window, "
            "or raise or unset MUSECTL_MAX_GENERATIONS.",
        )
    )
