"""Run one validated generation and save its media."""

from __future__ import annotations

import asyncio
import hashlib
import re
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from musectl.application.ports import (
    History,
    Lock,
    MediaGeneratorPort,
    Output,
    UsagePort,
)
from musectl.domain.conversation import ConversationId, name_chat
from musectl.domain.guards import (
    SpendGuard,
    cap_window,
    check_duplicate,
    check_pre_lock,
    check_spend_cap,
    duplicate_window,
)
from musectl.domain.history import (
    NOTHING_SENT,
    OutcomeStatus,
    RunOutcome,
    RunRecord,
    RunStart,
    completed,
)
from musectl.domain.inspect import Info, inspect, is_complete_mp3
from musectl.domain.media import (
    MediaKind,
    Turn,
    audio_format,
    extension_of,
    media_format,
)
from musectl.domain.problem import (
    MuseProblem,
    capture_failed,
    invalid_input,
    output_mismatch,
    quota_exhausted,
    unexpected,
)
from musectl.domain.usage import percent


@dataclass(frozen=True)
class Artifact:
    """A saved result and what its bytes say it is."""

    path: Path
    format: str
    size: int
    info: Info | None  # None for audio
    usage_before: int | None = None
    usage_after: int | None = None
    chat: ConversationId | None = None  # the side chat it went to; None for main
    run: RunRecord | None = None  # what the history keeps; None without a ``run``


async def generate(
    turn: Turn,
    *,
    gateway: MediaGeneratorPort,
    output: Output,
    lock: Callable[[], Lock],
    aspect: str | None = None,
    cost: bool = False,
    history: History | None = None,
    run: RunStart | None = None,
    guard: SpendGuard | None = None,
) -> Artifact:
    # Parsed before the prompt goes out: a bad value must not cost quota.
    ratio = None if aspect is None else _ratio(aspect)
    usage_port = gateway if isinstance(gateway, UsagePort) else None
    _check_pre_lock(guard, history)
    log = _RunLog(history, run)
    log.check()
    output.check()
    with lock():
        _check_in_lock(guard, history, run)
        _stop_if_cancelling()
        record = _Record()
        if isinstance(turn.chat, ConversationId):
            record.chat = turn.chat  # known even if the run stops before a reply
        started = time.monotonic()
        measure_after: UsagePort | None = None
        problem: MuseProblem | None = None
        try:
            record.usage_before = await _usage_before(usage_port, cost, log, turn.kind)
            measure_after = usage_port if cost else None
            log.start()
            artifact = await _save(turn, gateway, output, aspect, ratio, record)
            record.usage_after = await _read_usage(measure_after)
            record.status = "ok"
        except Exception as exc:
            problem = await record.failure(exc, turn, measure_after)
            raise
        except (KeyboardInterrupt, asyncio.CancelledError):
            record.status, record.problem_type = "interrupted", "interrupted"
            raise
        finally:
            done = log.finish(record, time.monotonic() - started)
            if problem is not None:
                problem.run = done
        return Artifact(
            artifact.path,
            artifact.format,
            artifact.size,
            artifact.info,
            usage_before=record.usage_before,
            usage_after=record.usage_after,
            chat=artifact.chat,
            run=done,
        )


async def _save(
    turn: Turn,
    gateway: MediaGeneratorPort,
    output: Output,
    aspect: str | None,
    ratio: tuple[int, int] | None,
    record: _Record,
) -> Artifact:
    """Inspect the returned media and record any saved file, even on a mismatch."""
    generated = await gateway.generate(turn)
    record.returned, record.chat = True, generated.chat
    data = generated.data
    detected, info, complete = _inspect_result(turn.kind, data, gateway)
    extension = extension_of(detected)
    path = output.write(data, extension)
    record.path, record.format, record.size = path, detected, len(data)
    record.sha256 = hashlib.sha256(data).hexdigest()
    record.info = info
    wrong_audio = turn.kind is MediaKind.AUDIO and detected != "mp3"
    if detected is None or wrong_audio or output.suffix_mismatch(extension):
        raise output_mismatch(f"saved file: {path}")
    if not complete:
        raise output_mismatch(f"incomplete {detected} file; saved file: {path}")
    if ratio and info:
        _check_aspect(info, ratio, aspect, path)
    return Artifact(path, detected, len(data), info, chat=generated.chat)


def _inspect_result(
    kind: MediaKind, data: bytes, gateway: MediaGeneratorPort
) -> tuple[str | None, Info | None, bool]:
    if kind is MediaKind.AUDIO:
        detected = audio_format(data)
        return detected, None, detected == "mp3" and is_complete_mp3(data)
    direct_video = kind is MediaKind.VIDEO and not isinstance(gateway, UsagePort)
    info = inspect(kind, data, require_video_data=direct_video)
    if info is not None:
        return info.format, info, True
    if direct_video:
        raise capture_failed(
            "the prompt was sent but the downloaded video is not a complete MP4"
        )
    return media_format(kind, data), None, False


def _check_aspect(
    info: Info, ratio: tuple[int, int], aspect: str | None, path: Path
) -> None:
    """Refuse media whose shape is more than 2 % away from ``ratio``."""
    wide, high = ratio
    if 50 * abs(info.width * high - info.height * wide) > info.height * wide:
        raise output_mismatch(
            f"asked for aspect ratio {aspect}, got {info.width}x{info.height}; "
            f"saved file: {path}"
        )


@dataclass
class _Record:
    """What the run history learns about one run as it goes."""

    status: OutcomeStatus = "fail"
    problem_type: str | None = None
    path: Path | None = None
    format: str | None = None
    size: int | None = None
    info: Info | None = None
    usage_before: int | None = None
    usage_after: int | None = None
    returned: bool = False  # the gateway gave back media
    chat: ConversationId | None = None
    detail: str | None = None
    sha256: str | None = None

    async def failure(
        self, exc: Exception, turn: Turn, measure_after: UsagePort | None
    ) -> MuseProblem | None:
        if isinstance(exc, MuseProblem):
            self.problem_type = exc.problem.type.rsplit("#", 1)[-1]
            if self.returned:
                name_chat(exc, turn.chat, self.chat)
        else:
            # Only the class name: a browser error message can carry session URLs.
            self.problem_type, self.detail = unexpected.slug, type(exc).__name__
        if measure_after is not None and self.problem_type not in NOTHING_SENT:
            self.usage_after = await _read_usage(measure_after)
            _add_usage(exc, self.usage_before, self.usage_after)
        if isinstance(exc, MuseProblem):
            self.detail = exc.problem.detail
            self.chat = exc.chat or self.chat
            return exc
        return None

    def outcome(self, seconds: float) -> RunOutcome:
        info = self.info
        return RunOutcome(
            self.status,
            self.problem_type,
            self.detail,
            None if self.path is None else str(self.path),
            self.format,
            self.size,
            info.width if info else None,
            info.height if info else None,
            info.duration_seconds if info else None,
            seconds,
            self.usage_before,
            self.usage_after,
            self.sha256,
            None if self.chat is None else self.chat.value,
        )


class _RunLog:
    """The run history of one generation."""

    def __init__(
        self,
        history: History | None,
        run: RunStart | None,
    ) -> None:
        self._history = history if run is not None else None
        self._run = run
        self._run_id: int | None = None
        self._started = False

    def check(self) -> None:
        if self._history is not None:
            self._history.check()

    def last_hit_a_limit(self) -> bool:
        try:
            rows = self._history.runs(1, False) if self._history is not None else []
        except Exception:  # noqa: BLE001 - history must not fail generation
            return False
        return any(row.problem_type == quota_exhausted.slug for row in rows)

    def quota_blocked(self, kind: MediaKind) -> bool:
        if self._history is None or self._run is None:
            raise invalid_input.refused(
                f"direct {kind.value} generation requires run history and run context; "
                "nothing was sent",
                remediation="Enable run history (MUSECTL_HISTORY=store or redacted) "
                "and provide run metadata.",
            )
        return self._history.quota_blocked(kind)

    def start(self) -> None:
        if self._history is None or self._run is None:
            return
        try:
            self._run_id = self._history.start(self._run)
        except Exception:  # noqa: BLE001
            # Whatever failed, no record means no send.
            raise invalid_input.refused(
                "could not write run history; nothing was sent",
                remediation="Run the command again when no other musectl runs. Upgrade "
                "musectl if a newer version wrote the history, see `musectl history "
                "clear`, or set MUSECTL_HISTORY=off with `--transport browser`.",
            ) from None
        self._started = True

    def finish(self, record: _Record, seconds: float) -> RunRecord | None:
        """Close the run and return its record, whether or not it could be stored."""
        if self._history is None or self._run is None or not self._started:
            return None
        outcome = record.outcome(seconds)
        try:
            self._history.finish(self._run_id, outcome)
        except Exception:  # noqa: BLE001 - history must not fail generation
            print("could not write run history", file=sys.stderr)
        return completed(self._run_id, self._run, outcome)


# A reading loads the chat and Settings; the gateway allows 20 s for each step.
USAGE_TIMEOUT_S = 60


def _stop_if_cancelling() -> None:
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError


_A_RESULT = {
    MediaKind.AUDIO: "speech",
    MediaKind.IMAGE: "an image",
    MediaKind.VIDEO: "a video",
}


def _check_without_usage(cost: bool, log: _RunLog, kind: MediaKind) -> None:
    if cost:
        raise invalid_input.not_sent("--cost requires a usage check. Nothing was sent.")
    if log.quota_blocked(kind):
        result = _A_RESULT[kind]
        raise replace(
            quota_exhausted,
            remediation=(
                f"After reset, generate {result} successfully with `--transport browser` "
                "in the same profile. This requires Chromium. `--repeat` cannot "
                "clear the warning."
            ),
        ).not_sent(
            f"this profile hit a quota limit and has not generated {result} successfully "
            "since. Current quota and reset time are unknown. Nothing was sent."
        )


async def _usage_before(
    gateway: UsagePort | None, cost: bool, log: _RunLog, kind: MediaKind
) -> int | None:
    """Check quota under the lock and return the initial percentage for --cost."""
    if gateway is None:
        _check_without_usage(cost, log, kind)
        return None

    usage = None
    if cost:
        usage = await gateway.read_usage()
    elif log.last_hit_a_limit():
        with suppress(Exception):
            usage = await asyncio.wait_for(gateway.read_usage(), USAGE_TIMEOUT_S)
        _stop_if_cancelling()  # a cleanup error can replace Ctrl+C
    if usage is not None and usage.exhausted:
        raise quota_exhausted.not_sent(f"{usage.used_up_detail}; nothing was sent")
    return usage.percent_used if usage is not None and cost else None


async def _read_usage(gateway: UsagePort | None) -> int | None:
    if gateway is None:
        return None
    try:
        return (
            await asyncio.wait_for(gateway.read_usage(), timeout=USAGE_TIMEOUT_S)
        ).percent_used
    except BaseException:  # noqa: BLE001 - Ctrl+C and cancellation cannot lose the file # NOSONAR
        return None


def _add_usage(exc: Exception, before: int | None, after: int | None) -> None:
    if isinstance(exc, MuseProblem):
        exc.problem = replace(
            exc.problem,
            detail=f"{exc.problem.detail}; usage before: {percent(before)}, "
            f"after: {percent(after)}",
        )


def _check_pre_lock(guard: SpendGuard | None, history: History | None) -> None:
    if guard is None:
        return
    history_off = history is None or history.policy == "off"
    check_pre_lock(guard, history_off=history_off)


def _check_in_lock(
    guard: SpendGuard | None, history: History | None, run: RunStart | None
) -> None:
    if guard is None or run is None or history is None:
        return
    if history.policy == "off":
        return
    now = datetime.now(UTC)
    if not guard.repeat:
        ended_since, open_since = duplicate_window(now)
        check_duplicate(
            history.recent(ended_since, open_since),
            run.command,
            run.prompt,
            run.references,
        )
    if guard.max_generations is not None:
        since = cap_window(now)
        check_spend_cap(history.recent(since, since), guard.max_generations)


def _ratio(aspect: str) -> tuple[int, int]:
    match = re.fullmatch(r"([1-9]\d{0,3}):([1-9]\d{0,3})", aspect, re.ASCII)
    if not match:
        raise invalid_input("aspect ratio must be W:H in positive whole numbers")
    return int(match[1]), int(match[2])
