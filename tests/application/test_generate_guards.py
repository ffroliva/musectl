"""Application-layer guard tests: duplicate guard, spend cap, no-spend and locking."""

from __future__ import annotations

import asyncio
import threading
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from musectl.adapters.output import FileOutput
from musectl.application.generate import generate
from musectl.domain.guards import DUPLICATE_WINDOW_S, LONGEST_DEADLINE_S, SpendGuard
from musectl.domain.history import RunOutcome, RunSource, RunStart
from musectl.domain.media import Generated, MediaKind, Turn
from musectl.domain.problem import MuseProblem, NotSent, generation_timeout
from tests.memory_history import MemoryHistory

RUN = RunStart("voice tts", MediaKind.AUDIO, "hello", "cli")


def _finish(
    history: MemoryHistory,
    run: RunStart,
    *,
    status: str = "fail",
    problem_type: str | None = "generation-timeout",
    path: str | None = None,
    age_s: float = 10.0,
) -> int:
    run_id = history.start(run)
    assert run_id is not None
    if status != "running":
        history.finish(
            run_id,
            RunOutcome(
                status,  # type: ignore[arg-type]
                problem_type,
                None,
                path,
                None,
                None,
                None,
                None,
                None,
                1.0,
                None,
                None,
            ),
        )
    ts = datetime.now(UTC) - timedelta(seconds=age_s)
    history._records[-1] = replace(
        history._records[-1],
        started_at=ts,
        finished_at=None if status == "running" else ts,
    )
    return run_id


@pytest.mark.parametrize(
    ("status", "problem_type"),
    [
        ("running", None),
        ("interrupted", "interrupted"),
        ("fail", "generation-timeout"),
        ("fail", "submit-unconfirmed"),
        ("fail", "no-media"),
    ],
)
def test_duplicate_guard_refuses_uncertain_recent_run_and_names_history_show(
    tmp_path: Path, gateway, status: str, problem_type: str | None
) -> None:
    history = MemoryHistory()
    run_id = _finish(history, RUN, status=status, problem_type=problem_type)
    with pytest.raises(NotSent) as exc:
        asyncio.run(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=history,
                run=RUN,
                guard=SpendGuard(),
            )
        )
    assert exc.value.problem.type.endswith("#duplicate-prompt")
    assert f"musectl history show {run_id}" in exc.value.problem.detail
    assert gateway.turns == []
    assert len(history.runs(10, False)) == 1


def test_duplicate_guard_allows_succeeded_nothing_sent_expired_and_repeat(
    tmp_path: Path, gateway
) -> None:
    history = MemoryHistory()
    _finish(history, RUN, status="ok", problem_type=None, path="a.mp3")
    _finish(history, RUN, status="fail", problem_type="network")
    _finish(
        history,
        RUN,
        status="fail",
        problem_type="generation-timeout",
        age_s=DUPLICATE_WINDOW_S + 60,
    )
    _finish(
        history,
        RUN,
        status="running",
        problem_type=None,
        age_s=DUPLICATE_WINDOW_S + LONGEST_DEADLINE_S + 60,
    )

    asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip1"),
            lock=nullcontext,
            history=history,
            run=RUN,
            guard=SpendGuard(),
        )
    )
    assert len(gateway.turns) == 1

    _finish(history, RUN, status="fail", problem_type="generation-timeout")
    asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip2"),
            lock=nullcontext,
            history=history,
            run=RUN,
            guard=SpendGuard(repeat=True),
        )
    )
    assert len(gateway.turns) == 2


def test_spend_cap_counts_24h_may_have_been_sent_and_repeat_does_not_bypass(
    tmp_path: Path, gateway
) -> None:
    history = MemoryHistory()
    other = RunStart("image t2i", MediaKind.IMAGE, "a fox", "cli")
    _finish(
        history, other, status="ok", problem_type=None, path="old.webp", age_s=25 * 3600
    )
    _finish(history, other, status="fail", problem_type="network", age_s=60)
    _finish(history, other, status="ok", problem_type=None, path="new.webp", age_s=3600)
    _finish(history, other, status="interrupted", problem_type="interrupted", age_s=120)

    with pytest.raises(NotSent) as exc:
        asyncio.run(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=history,
                run=RUN,
                guard=SpendGuard(max_generations=2, repeat=True),
            )
        )
    assert exc.value.problem.type.endswith("#spend-limit")
    assert gateway.turns == []

    # Under the cap (3 > 2), generation succeeds.
    asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
            history=history,
            run=RUN,
            guard=SpendGuard(max_generations=3),
        )
    )
    assert len(gateway.turns) == 1


def test_no_spend_refuses_before_output_lock_usage_and_gateway(
    tmp_path: Path, gateway
) -> None:
    events: list[str] = []

    class TrackingOutput(FileOutput):
        def check(self) -> None:
            events.append("output")
            super().check()

    class TrackingLock:
        def __enter__(self) -> None:
            events.append("lock")

        def __exit__(self, *args: object) -> bool:
            return False

    async def fail_usage():
        events.append("usage")
        raise AssertionError("usage must not be read")

    gateway.read_usage = fail_usage
    with pytest.raises(NotSent) as exc:
        asyncio.run(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=TrackingOutput(None, tmp_path, "clip"),
                lock=TrackingLock,
                cost=True,
                history=MemoryHistory(),
                run=RUN,
                guard=SpendGuard(no_spend=True, repeat=True),
            )
        )
    assert exc.value.problem.type.endswith("#spend-limit")
    assert events == []
    assert gateway.turns == []


def test_history_off_refuses_cap_but_silently_skips_duplicate_guard(
    tmp_path: Path, gateway
) -> None:
    history = MemoryHistory("off")
    with pytest.raises(MuseProblem, match="MUSECTL_HISTORY") as exc:
        asyncio.run(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=history,
                run=RUN,
                guard=SpendGuard(max_generations=1),
            )
        )
    assert exc.value.problem.type.endswith("#invalid-input")
    assert gateway.turns == []

    # Without cap, history=off skips duplicate guard silently.
    asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
            history=history,
            run=RUN,
            guard=SpendGuard(),
        )
    )
    assert len(gateway.turns) == 1


def test_guard_check_runs_while_generation_lock_is_held(
    tmp_path: Path, gateway
) -> None:
    events: list[str] = []

    class TrackingLock:
        def __enter__(self) -> None:
            events.append("lock-enter")

        def __exit__(self, *args: object) -> bool:
            events.append("lock-exit")
            return False

    class TrackingHistory(MemoryHistory):
        def recent(self, ended_since: datetime, open_since: datetime):
            events.append("recent")
            return super().recent(ended_since, open_since)

        def start(self, run: RunStart) -> int | None:
            events.append("start")
            return super().start(run)

    asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=TrackingLock,
            history=TrackingHistory(),
            run=RUN,
            guard=SpendGuard(max_generations=5),
        )
    )
    assert events == ["lock-enter", "recent", "recent", "start", "lock-exit"]


@pytest.mark.parametrize(
    ("guard", "first_error", "second_slug"),
    [
        (SpendGuard(), generation_timeout("late"), "duplicate-prompt"),
        (SpendGuard(max_generations=1), None, "spend-limit"),
    ],
)
def test_two_concurrent_commands_second_sees_first_under_lock(
    tmp_path: Path,
    gateway,
    guard: SpendGuard,
    first_error: MuseProblem | None,
    second_slug: str,
) -> None:
    """Two runs started together serialize on the lock; the second sees the first's record."""
    mutex = threading.Lock()
    history = MemoryHistory()
    first_entered = threading.Event()
    second_started = threading.Event()
    outcomes: list[str] = []

    async def slow_generate(turn: Turn) -> Generated:
        gateway.turns.append(turn)
        first_entered.set()
        second_started.wait(timeout=5)
        if first_error is not None:
            raise first_error
        return Generated(gateway.media)

    gateway.generate = slow_generate

    def worker(name: str, wait_for_first: bool) -> None:
        if wait_for_first:
            first_entered.wait(timeout=5)
            second_started.set()
        try:
            asyncio.run(
                generate(
                    Turn("hello", MediaKind.AUDIO, 900),
                    gateway=gateway,
                    output=FileOutput(None, tmp_path, name),
                    lock=lambda: mutex,
                    history=history,
                    run=RUN,
                    guard=guard,
                )
            )
            outcomes.append("ok")
        except MuseProblem as exc:
            outcomes.append(exc.problem.type.rsplit("#", 1)[-1])

    t1 = threading.Thread(target=worker, args=("one", False))
    t2 = threading.Thread(target=worker, args=("two", True))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert len(gateway.turns) == 1
    assert second_slug in outcomes
    expected_first = "ok" if first_error is None else "generation-timeout"
    assert sorted(outcomes) == sorted([expected_first, second_slug])


def test_spend_cap_refuses_before_sending_when_history_cannot_be_written(
    tmp_path: Path, gateway, capsys: pytest.CaptureFixture[str]
) -> None:
    class ReadOnlyHistory(MemoryHistory):
        def start(self, run: RunStart) -> int | None:
            raise OSError("read-only database")

    with pytest.raises(NotSent) as exc:
        asyncio.run(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=ReadOnlyHistory(),
                run=RUN,
                guard=SpendGuard(max_generations=1),
            )
        )
    assert exc.value.problem.exit_code == 2
    assert gateway.turns == []
    assert "read-only database" not in exc.value.problem.detail

    # History writes are required before every send.
    with pytest.raises(NotSent):
        asyncio.run(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=ReadOnlyHistory(),
                run=RUN,
                guard=SpendGuard(),
            )
        )
    assert gateway.turns == []
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("source", "advice"), [("cli", "MUSECTL_HISTORY=off"), ("mcp", "person")]
)
def test_an_unrecorded_run_never_tells_an_agent_to_drop_the_record(
    tmp_path: Path, gateway, source: RunSource, advice: str
) -> None:
    class ReadOnlyHistory(MemoryHistory):
        def start(self, run: RunStart) -> int | None:
            raise OSError("read-only database")

    with pytest.raises(NotSent) as exc:
        asyncio.run(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=ReadOnlyHistory(),
                run=replace(RUN, source=source),
                guard=SpendGuard(),
            )
        )
    remediation = exc.value.problem.remediation
    assert advice in remediation
    assert ("clear" in remediation) is (source == "cli")
    assert ("off" in remediation) is (source == "cli")


def test_cancel_during_history_check_stops_before_recording_or_sending(
    tmp_path: Path, gateway
) -> None:
    class CancellingHistory(MemoryHistory):
        def recent(self, ended_since: datetime, open_since: datetime):
            task = asyncio.current_task()
            assert task is not None
            task.cancel()
            return super().recent(ended_since, open_since)

    async def yielding_generate(turn: Turn) -> Generated:
        await asyncio.sleep(0)
        gateway.turns.append(turn)
        return Generated(gateway.media)

    gateway.generate = yielding_generate
    history = CancellingHistory()

    async def scenario() -> None:
        await generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
            history=history,
            run=RUN,
            guard=SpendGuard(max_generations=5),
        )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scenario())
    assert gateway.turns == []
    assert history.runs(10, False) == []
