"""Map transport failures to stable public problems."""

from enum import StrEnum

from musectl.domain.problem import (
    MuseProblem,
    NotSent,
    busy,
    generation_timeout,
    interrupted,
    invalid_input,
    network,
    not_found,
    not_logged_in,
    protocol_changed,
    rate_limited,
    submit_unconfirmed,
    write_unconfirmed,
)


class Effect(StrEnum):
    READ = "read"
    SPEND = "spend"
    MUTATE = "mutate"


class Stage(StrEnum):
    BEFORE_DISPATCH = "before-dispatch"
    AFTER_DISPATCH = "after-dispatch"
    AWAITING_RESULT = "awaiting-result"


class FailureKind(StrEnum):
    NO_SESSION = "no-session"
    AUTH_REJECTED = "auth-rejected"
    LAYOUT_CHANGED = "layout-changed"
    UNREACHABLE = "unreachable"
    TIMEOUT = "timeout"
    CLOSED = "closed"
    RESET = "reset"
    MALFORMED = "malformed"
    BUSY = "busy"
    INVALID = "invalid"
    INTERRUPTED = "interrupted"
    RATE_LIMITED = "rate-limited"


def _unconfirmed(effect: Effect):
    return submit_unconfirmed if effect == Effect.SPEND else write_unconfirmed


def _detail(kind: str, route: str = "") -> str:
    return f"{kind} while communicating with Muse" + (f" at {route}" if route else "")


def problem_for_failure(
    kind: FailureKind, stage: Stage, effect: Effect, route: str = ""
) -> MuseProblem:
    before = stage == Stage.BEFORE_DISPATCH
    if kind == FailureKind.INTERRUPTED:
        chosen = interrupted
    elif (
        not before
        and kind in (FailureKind.TIMEOUT, FailureKind.CLOSED)
        and stage == Stage.AWAITING_RESULT
        and effect == Effect.SPEND
    ):
        chosen = generation_timeout
    elif not before and effect != Effect.READ:
        chosen = _unconfirmed(effect)
    elif kind in (FailureKind.NO_SESSION, FailureKind.AUTH_REJECTED):
        chosen = not_logged_in
    elif kind in (FailureKind.LAYOUT_CHANGED, FailureKind.MALFORMED) or (
        kind == FailureKind.INVALID and not before
    ):
        chosen = protocol_changed
    elif kind in (
        FailureKind.UNREACHABLE,
        FailureKind.TIMEOUT,
        FailureKind.CLOSED,
        FailureKind.RESET,
    ):
        chosen = network
    elif kind == FailureKind.BUSY:
        chosen = busy
    elif kind == FailureKind.RATE_LIMITED:
        chosen = rate_limited
    else:
        chosen = invalid_input
    detail = _detail(kind.value, route)
    return chosen.not_sent(detail) if before else chosen(detail)


def problem_for_status(status: int, effect: Effect, route: str) -> MuseProblem:
    if 200 <= status < 300:
        raise ValueError("successful status has no problem")
    if effect != Effect.READ:
        chosen = _unconfirmed(effect)
    elif status in (401, 403):
        chosen = not_logged_in
    elif status == 404:
        chosen = not_found
    elif status in (409, 423, 429):
        chosen = busy
    elif status >= 500:
        chosen = network
    else:
        chosen = protocol_changed
    return chosen(f"HTTP status {status} from Muse at {route}")


class Flow:
    """One command's exchange with Muse, with a permanent dispatch latch."""

    def __init__(self) -> None:
        self._dispatched_effect: Effect | None = None

    def mark_dispatched(self, effect: Effect) -> None:
        if self._dispatched_effect is None and effect in (Effect.SPEND, Effect.MUTATE):
            self._dispatched_effect = effect

    @property
    def dispatched_effect(self) -> Effect | None:
        return self._dispatched_effect

    def problem(
        self, kind: FailureKind, stage: Stage, effect: Effect, route: str = ""
    ) -> MuseProblem:
        actual = self._dispatched_effect or effect
        actual_stage = (
            Stage.AFTER_DISPATCH
            if self._dispatched_effect is not None and stage == Stage.BEFORE_DISPATCH
            else stage
        )
        result = problem_for_failure(kind, actual_stage, actual, route)
        if self._dispatched_effect is not None and isinstance(result, NotSent):
            return MuseProblem(result.problem)
        return result

    def status_problem(self, status: int, effect: Effect, route: str) -> MuseProblem:
        return problem_for_status(status, self._dispatched_effect or effect, route)
