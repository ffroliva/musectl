"""Pure domain rules for the CLI duplicate guard, spend cap and no-spend mode."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from musectl.domain.guards import (
    DUPLICATE_WINDOW_S,
    LONGEST_DEADLINE_S,
    SPEND_CAP_WINDOW_S,
    SpendGuard,
    cap_window,
    check_duplicate,
    check_pre_lock,
    check_spend_cap,
    duplicate_window,
    is_uncertain_outcome,
    may_have_been_sent,
    parse_max_generations,
    parse_no_spend,
)
from musectl.domain.history import (
    NOTHING_SENT,
    Reference,
    RunRecord,
    RunStatus,
    prompt_hash,
)
from musectl.domain.problem import MuseProblem, NotSent


def _row(
    run_id: int = 7,
    *,
    status: RunStatus = "fail",
    command: str = "image t2i",
    prompt: str = "a red fox",
    problem_type: str | None = "generation-timeout",
    path: str | None = None,
    references: tuple[Reference, ...] | None = (),
) -> RunRecord:
    now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    return RunRecord(
        id=run_id,
        started_at=now,
        finished_at=None if status == "running" else now,
        status=status,
        command=command,
        prompt=prompt,
        prompt_sha256=prompt_hash(prompt),
        source="cli",
        problem_type=problem_type,
        detail=None,
        path=path,
        format=None,
        bytes=None,
        width=None,
        height=None,
        duration_seconds=None,
        elapsed_seconds=1.0,
        usage_before=None,
        usage_after=None,
        references=references,
    )


@pytest.mark.parametrize("raw", ["true", "TRUE", "True", "1", "yes", "YES", "Yes"])
def test_parse_no_spend_accepts_truthy_values_in_any_case(raw: str) -> None:
    assert parse_no_spend(raw) is True


@pytest.mark.parametrize("raw", [None, "", "false", "FALSE", "0", "no", "NO", "No"])
def test_parse_no_spend_accepts_unset_and_falsy_values(raw: str | None) -> None:
    assert parse_no_spend(raw) is False


@pytest.mark.parametrize("raw", ["maybe", "2", "on", "off", "tru", " "])
def test_parse_no_spend_refuses_invalid_values(raw: str) -> None:
    with pytest.raises(NotSent, match="MUSECTL_NO_SPEND") as exc:
        parse_no_spend(raw)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert exc.value.problem.exit_code == 2


@pytest.mark.parametrize(
    ("raw", "expected"), [(None, None), ("", None), ("1", 1), ("25", 25)]
)
def test_parse_max_generations_valid(raw: str | None, expected: int | None) -> None:
    assert parse_max_generations(raw) == expected


@pytest.mark.parametrize("raw", ["0", "-1", "+1", "1.5", "ten", " ", "\u0661"])
def test_parse_max_generations_refuses_invalid_values(raw: str) -> None:
    with pytest.raises(NotSent, match="MUSECTL_MAX_GENERATIONS") as exc:
        parse_max_generations(raw)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert exc.value.problem.exit_code == 2


@pytest.mark.parametrize("raw", ["1" * 10, "9" * 5000])
def test_parse_max_generations_refuses_more_than_nine_digits(raw: str) -> None:
    with pytest.raises(NotSent, match="MUSECTL_MAX_GENERATIONS") as exc:
        parse_max_generations(raw)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert exc.value.problem.exit_code == 2
    assert parse_max_generations("9" * 9) == 999_999_999


def test_uncertain_and_sent_classification() -> None:
    assert is_uncertain_outcome(_row(status="running", problem_type=None)) is True
    assert (
        is_uncertain_outcome(_row(status="interrupted", problem_type="interrupted"))
        is True
    )
    for slug in (
        "submit-unconfirmed",
        "ambiguous-result",
        "generation-timeout",
        "no-media",
        "quota-exhausted",
        "capture-failed",
        "unexpected",
    ):
        row = _row(status="fail", problem_type=slug)
        assert is_uncertain_outcome(row) is True
        assert may_have_been_sent(row) is True

    # Succeeded runs and failures with a saved file are not uncertain, but were sent.
    ok_row = _row(status="ok", problem_type=None, path="out.webp")
    assert is_uncertain_outcome(ok_row) is False
    assert may_have_been_sent(ok_row) is True

    mismatch_row = _row(status="fail", problem_type="output-mismatch", path="out.png")
    assert is_uncertain_outcome(mismatch_row) is False
    assert may_have_been_sent(mismatch_row) is True

    for slug in NOTHING_SENT:
        row = _row(status="fail", problem_type=slug)
        assert is_uncertain_outcome(row) is False
        assert may_have_been_sent(row) is False


def test_windows_match_mcp_and_24_hours() -> None:
    now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    assert DUPLICATE_WINDOW_S == 900
    assert LONGEST_DEADLINE_S == 1200
    assert SPEND_CAP_WINDOW_S == 86400
    assert duplicate_window(now) == (
        now - timedelta(seconds=900),
        now - timedelta(seconds=2100),
    )
    assert cap_window(now) == now - timedelta(hours=24)


def test_check_duplicate_refuses_uncertain_same_operation_and_prompt() -> None:
    rows = [
        _row(1, status="ok", problem_type=None, path="a.webp"),
        _row(2, status="fail", problem_type="network"),
        _row(3, command="video t2v", status="fail", problem_type="generation-timeout"),
        _row(4, prompt="other", status="fail", problem_type="generation-timeout"),
    ]
    check_duplicate(rows, "image t2i", "a red fox")

    uncertain = _row(42, status="fail", problem_type="generation-timeout")
    with pytest.raises(NotSent) as exc:
        check_duplicate([*rows, uncertain], "image t2i", "a red fox")
    assert exc.value.problem.type.endswith("#duplicate-prompt")
    assert "42" in exc.value.problem.detail
    assert "musectl history show 42" in exc.value.problem.detail


@pytest.mark.parametrize("command", ["video r2v", "video i2v", "video t2v"])
def test_an_uncertain_run_blocks_every_command_that_makes_the_same_media(
    command: str,
) -> None:
    timed_out = _row(5, command="video t2v")
    with pytest.raises(NotSent):
        check_duplicate([timed_out], command, "a red fox")
    check_duplicate([timed_out], "image t2i", "a red fox")


def test_check_duplicate_empty_prompt_compares_reference_hashes() -> None:
    ref_a = (Reference("a.png", "a" * 64, 10),)
    ref_b = (Reference("b.png", "b" * 64, 10),)
    uncertain_a = _row(11, command="video i2v", prompt="", references=ref_a)
    check_duplicate([uncertain_a], "video i2v", "", ref_b)
    with pytest.raises(NotSent):
        check_duplicate([uncertain_a], "video i2v", "", ref_a)
    old_row = _row(12, command="video i2v", prompt="", references=None)
    with pytest.raises(NotSent):
        check_duplicate([old_row], "video i2v", "", ref_b)


def test_check_spend_cap_counts_only_may_have_been_sent() -> None:
    rows = [
        _row(1, status="ok", problem_type=None, path="a.webp"),
        _row(2, status="fail", problem_type="network"),
        _row(3, status="interrupted", problem_type="interrupted"),
        _row(4, status="fail", problem_type="busy"),
    ]
    check_spend_cap(rows, 3)
    with pytest.raises(NotSent) as exc:
        check_spend_cap(rows, 2)
    assert exc.value.problem.type.endswith("#spend-limit")
    assert exc.value.problem.title == "Generation limit reached"
    assert "MUSECTL_MAX_GENERATIONS" in exc.value.problem.remediation
    assert exc.value.problem.exit_code == 2


def test_check_pre_lock_refuses_no_spend_and_cap_without_history() -> None:
    with pytest.raises(NotSent) as exc:
        check_pre_lock(SpendGuard(no_spend=True), history_off=False)
    assert exc.value.problem.type.endswith("#spend-limit")
    assert exc.value.problem.title == "Generation limit reached"
    assert "MUSECTL_NO_SPEND" in exc.value.problem.remediation
    assert exc.value.problem.exit_code == 2

    with pytest.raises(MuseProblem, match="MUSECTL_HISTORY") as exc2:
        check_pre_lock(SpendGuard(max_generations=5), history_off=True)
    assert exc2.value.problem.type.endswith("#invalid-input")
    assert exc2.value.problem.exit_code == 2


@pytest.mark.parametrize(
    "refuse",
    [
        lambda: check_pre_lock(
            SpendGuard(no_spend=True, agent=True), history_off=False
        ),
        lambda: check_pre_lock(
            SpendGuard(max_generations=5, agent=True), history_off=True
        ),
        lambda: check_spend_cap([_row(status="ok")], 1, agent=True),
        lambda: check_duplicate(
            [_row(status="interrupted")], "image t2i", "a red fox", agent=True
        ),
    ],
)
def test_no_refusal_tells_an_agent_how_to_get_past_it(
    refuse: Callable[[], None],
) -> None:
    with pytest.raises(NotSent) as caught:
        refuse()
    problem = caught.value.problem
    text = f"{problem.detail} {problem.remediation}".lower()
    assert "person" in text
    assert not any(
        word in text for word in ("--repeat", "unset", "raise", "set musectl")
    )
