"""MCP result envelopes shared by tool modules."""

from __future__ import annotations

import inspect
import json
import time
from collections.abc import Awaitable, Callable
from typing import Literal

from mcp.types import CallToolResult, TextContent

from musectl.cli import Result
from musectl.domain.generation_record import failure_body
from musectl.domain.problem import MuseProblem, ProblemDetails, unexpected


def _record_mcp(
    tool: str | None,
    *,
    exit_code: int,
    problem_slug: str | None,
    duration_seconds: float,
    transport: Literal["noise", "browser", "cache"] | None = None,
    fallback: bool = False,
    exc: BaseException | None = None,
) -> None:
    if not tool:
        return
    try:
        from musectl import configurator
        from musectl.domain.telemetry import TelemetryEvent, crash_key

        configurator.record_telemetry(
            TelemetryEvent(
                command=tool,
                exit_code=exit_code,
                problem_slug=problem_slug,
                duration_seconds=duration_seconds,
                surface="mcp",
                transport=transport,
                fallback=fallback,
                crash=crash_key(exc) if exc is not None else None,
            ),
            after_command=False,
        )
    except Exception:  # noqa: BLE001 - telemetry is strictly fail-open
        return


async def answer(
    work: Callable[[], Awaitable[Result] | Result], *, tool: str | None = None
) -> CallToolResult:
    """Return a CLI result or its stable failure envelope."""
    started = time.monotonic()
    try:
        result = work()
        if inspect.isawaitable(result):
            result = await result
        response = envelope(result.data, failed=False)
        _record_mcp(
            tool,
            exit_code=result.exit_code,
            problem_slug=None,
            duration_seconds=time.monotonic() - started,
            transport=result.transport,
            fallback=result.fallback,
        )
        return response
    except MuseProblem as exc:
        response = failure(exc.problem, exc)
        _record_mcp(
            tool,
            exit_code=exc.problem.exit_code,
            problem_slug=exc.problem.type.rsplit("#", 1)[-1],
            duration_seconds=time.monotonic() - started,
        )
        return response
    except Exception as exc:  # noqa: BLE001 - last line of defence
        problem = unexpected(type(exc).__name__).problem
        response = failure(problem)
        _record_mcp(
            tool,
            exit_code=problem.exit_code,
            problem_slug=problem.type.rsplit("#", 1)[-1],
            duration_seconds=time.monotonic() - started,
            exc=exc,
        )
        return response


def failure(problem: ProblemDetails, exc: MuseProblem | None = None) -> CallToolResult:
    return envelope(failure_body(problem, exc), failed=True)


def envelope(body: dict[str, object], *, failed: bool) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(body))],
        structured_content=body,
        is_error=failed,
    )
