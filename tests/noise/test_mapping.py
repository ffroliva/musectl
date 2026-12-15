import pytest

from musectl.adapters.noise.mapping import (
    Effect,
    FailureKind,
    Flow,
    Stage,
    problem_for_failure,
    problem_for_status,
)
from musectl.domain.problem import MuseProblem, NotSent

EXPECTED = {
    FailureKind.NO_SESSION: (
        "not-logged-in",
        "not-logged-in",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.AUTH_REJECTED: (
        "not-logged-in",
        "not-logged-in",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.LAYOUT_CHANGED: (
        "protocol-changed",
        "protocol-changed",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.MALFORMED: (
        "protocol-changed",
        "protocol-changed",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.UNREACHABLE: (
        "network",
        "network",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.TIMEOUT: (
        "network",
        "network",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.CLOSED: (
        "network",
        "network",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.RESET: (
        "network",
        "network",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.BUSY: ("busy", "busy", "submit-unconfirmed", "write-unconfirmed"),
    FailureKind.INVALID: (
        "invalid-input",
        "protocol-changed",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.RATE_LIMITED: (
        "rate-limited",
        "rate-limited",
        "submit-unconfirmed",
        "write-unconfirmed",
    ),
    FailureKind.INTERRUPTED: (
        "interrupted",
        "interrupted",
        "interrupted",
        "interrupted",
    ),
}


@pytest.mark.parametrize("kind", FailureKind)
@pytest.mark.parametrize("stage", Stage)
@pytest.mark.parametrize("effect", Effect)
def test_failure_mapping_all_rows_stages_and_effects(kind, stage, effect):
    problem = problem_for_failure(kind, stage, effect, "/chat/history")
    slug = problem.problem.type.rsplit("#", 1)[-1]
    if stage == Stage.BEFORE_DISPATCH or effect == Effect.READ:
        col = (
            0 if stage == Stage.BEFORE_DISPATCH or stage == Stage.AFTER_DISPATCH else 1
        )
        if stage == Stage.AFTER_DISPATCH and kind == FailureKind.INVALID:
            col = 1
        if stage == Stage.AWAITING_RESULT:
            col = 1
    else:
        col = 2 if effect == Effect.SPEND else 3
        if (
            kind in (FailureKind.TIMEOUT, FailureKind.CLOSED)
            and stage == Stage.AWAITING_RESULT
            and effect == Effect.SPEND
        ):
            assert slug == "generation-timeout"
            return
    assert slug == EXPECTED[kind][col]
    assert isinstance(problem, NotSent) is (stage == Stage.BEFORE_DISPATCH)
    assert "/chat/history" in problem.problem.detail
    assert "exception" not in problem.problem.detail


@pytest.mark.parametrize(
    "status,slug",
    [
        (401, "not-logged-in"),
        (403, "not-logged-in"),
        (404, "not-found"),
        (409, "busy"),
        (423, "busy"),
        (429, "busy"),
        (400, "protocol-changed"),
        (500, "network"),
        (599, "network"),
    ],
)
def test_status_mapping(status, slug):
    assert problem_for_status(
        status, Effect.READ, "/chat/history"
    ).problem.type.endswith("#" + slug)


@pytest.mark.parametrize("status", [400, 401, 404, 409, 500])
@pytest.mark.parametrize(
    "effect,slug",
    [(Effect.SPEND, "submit-unconfirmed"), (Effect.MUTATE, "write-unconfirmed")],
)
def test_non_success_status_for_changes_is_unconfirmed(status, effect, slug):
    assert problem_for_status(status, effect, "/chat/history").problem.type.endswith(
        "#" + slug
    )


def test_success_status_is_programming_error():
    with pytest.raises(ValueError):
        problem_for_status(204, Effect.READ, "/x")


@pytest.mark.parametrize("kind", FailureKind)
def test_before_dispatch_always_not_sent(kind):
    assert isinstance(
        problem_for_failure(kind, Stage.BEFORE_DISPATCH, Effect.READ), NotSent
    )


def test_flow_latch_persists_and_overrides_read_failure():
    flow = Flow()
    flow.mark_dispatched(Effect.SPEND)
    failure = flow.problem(FailureKind.UNREACHABLE, Stage.BEFORE_DISPATCH, Effect.READ)
    assert failure.problem.type.endswith("#submit-unconfirmed")
    assert not isinstance(failure, NotSent)
    assert flow.dispatched_effect == Effect.SPEND


def test_flow_latch_first_effect_wins():
    flow = Flow()
    flow.mark_dispatched(Effect.SPEND)
    flow.mark_dispatched(Effect.MUTATE)
    assert flow.dispatched_effect == Effect.SPEND


def test_flow_status_uses_latch():
    flow = Flow()
    flow.mark_dispatched(Effect.MUTATE)
    assert flow.status_problem(404, Effect.READ, "/x").problem.type.endswith(
        "#write-unconfirmed"
    )


def test_flow_latched_spend_timeout_keeps_generation_timeout():
    flow = Flow()
    flow.mark_dispatched(Effect.SPEND)
    problem = flow.problem(
        FailureKind.TIMEOUT, Stage.AWAITING_RESULT, Effect.READ, "/chat/history"
    )
    assert problem.problem.type.endswith("#generation-timeout")
    assert not isinstance(problem, NotSent)


def test_mark_then_raise_failure_is_not_sent():
    flow = Flow()
    flow.mark_dispatched(Effect.SPEND)
    with pytest.raises(MuseProblem) as caught:
        raise flow.problem(FailureKind.TIMEOUT, Stage.BEFORE_DISPATCH, Effect.SPEND)
    assert not isinstance(caught.value, NotSent)
