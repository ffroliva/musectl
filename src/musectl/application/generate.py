"""Run one validated generation and save its media."""

from __future__ import annotations

import asyncio
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from musectl.application.ports import History, Lock, MuseGateway, Output
from musectl.domain.history import NOTHING_SENT, RunOutcome, RunStart
from musectl.domain.inspect import Info, inspect
from musectl.domain.media import MediaKind, Turn, audio_format, extension_of
from musectl.domain.problem import MuseProblem, invalid_input, output_mismatch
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


async def generate(
    turn: Turn,
    *,
    gateway: MuseGateway,
    output: Output,
    lock: Callable[[], Lock],
    aspect: str | None = None,
    cost: bool = False,
    history: History | None = None,
    run: RunStart | None = None,
) -> Artifact:
    # Parsed before the prompt goes out: a bad value must not cost quota.
    ratio = None if aspect is None else _ratio(aspect)
    if history is not None and run is not None:
        history.check()
    output.check()
    with lock():
        run_id = None
        history_started = False
        history_warned = False
        started = time.monotonic()
        status = "fail"
        problem_type = None
        artifact = None
        written_path: Path | None = None
        written_format: str | None = None
        written_size: int | None = None
        written_info: Info | None = None
        usage_before: int | None = None
        usage_after: int | None = None
        has_usage_before = False
        try:
            usage_before = (await gateway.read_usage()).percent_used if cost else None
            has_usage_before = True
            if history is not None and run is not None:
                try:
                    run_id = history.start(run)
                except Exception:  # noqa: BLE001 - history must not fail generation
                    print("could not write run history", file=sys.stderr)
                    history_warned = True
                history_started = True
            data = await gateway.generate(turn)
            info = None
            if turn.kind is MediaKind.AUDIO:
                detected = audio_format(data)
            else:
                info = inspect(turn.kind, data)
                detected = info.format if info else None
            extension = extension_of(detected)
            path = output.write(data, extension)
            written_path, written_format, written_size = path, detected, len(data)
            written_info = info
            wrong_audio = turn.kind is MediaKind.AUDIO and detected != "mp3"
            if detected is None or wrong_audio or output.suffix_mismatch(extension):
                raise output_mismatch(f"saved file: {path}")
            if ratio and info:
                wide, high = ratio
                if (
                    50 * abs(info.width * high - info.height * wide)
                    > info.height * wide
                ):
                    raise output_mismatch(
                        f"asked for aspect ratio {aspect}, got {info.width}x{info.height}; "
                        f"saved file: {path}"
                    )
            usage_after = await _read_usage(gateway) if cost else None
            artifact = Artifact(
                path, detected, len(data), info, usage_before, usage_after
            )
            status = "ok"
        except Exception as exc:
            if isinstance(exc, MuseProblem):
                problem_type = exc.problem.type.rsplit("#", 1)[-1]
            if cost and has_usage_before and problem_type not in NOTHING_SENT:
                usage_after = await _read_usage(gateway)
                _add_usage(exc, usage_before, usage_after)
            raise
        finally:
            if history is not None and run is not None and history_started:
                outcome = RunOutcome(
                    status,
                    problem_type,
                    None,  # detail: recorded by no command
                    None if written_path is None else str(written_path),
                    written_format,
                    written_size,
                    written_info.width if written_info else None,
                    written_info.height if written_info else None,
                    written_info.duration_seconds if written_info else None,
                    time.monotonic() - started,
                    usage_before,
                    usage_after,
                )
                try:
                    history.finish(run_id, outcome)
                except Exception:  # noqa: BLE001 - history must not fail generation
                    if not history_warned:
                        print("could not write run history", file=sys.stderr)
    if artifact is None:  # only reachable if control flow above is changed
        raise RuntimeError("generation returned without an artifact")
    return artifact


# A reading loads the chat and Settings; the gateway allows 20 s for each step.
USAGE_TIMEOUT_S = 60


async def _read_usage(gateway: MuseGateway) -> int | None:
    try:
        return (
            await asyncio.wait_for(gateway.read_usage(), timeout=USAGE_TIMEOUT_S)
        ).percent_used
    except BaseException:  # noqa: BLE001 - Ctrl+C and cancellation cannot lose the file
        return None


def _add_usage(exc: Exception, before: int | None, after: int | None) -> None:
    if isinstance(exc, MuseProblem):
        exc.problem = replace(
            exc.problem,
            detail=f"{exc.problem.detail}; usage before: {percent(before)}, "
            f"after: {percent(after)}",
        )


def _ratio(aspect: str) -> tuple[int, int]:
    match = re.fullmatch(r"([1-9]\d{0,3}):([1-9]\d{0,3})", aspect, re.ASCII)
    if not match:
        raise invalid_input("aspect ratio must be W:H in positive whole numbers")
    return int(match[1]), int(match[2])
