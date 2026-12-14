"""MCP result envelopes shared by tool modules."""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable

from mcp.types import CallToolResult, TextContent

from musectl.cli import Result
from musectl.domain.problem import MuseProblem, ProblemDetails, unexpected


async def answer(work: Callable[[], Awaitable[Result] | Result]) -> CallToolResult:
    """Return a CLI result or its stable failure envelope."""
    try:
        result = work()
        if inspect.isawaitable(result):
            result = await result
        return envelope(result.data, failed=False)
    except MuseProblem as exc:
        return failure(exc.problem)
    except Exception as exc:  # noqa: BLE001
        return failure(unexpected(type(exc).__name__).problem)


def failure(problem: ProblemDetails) -> CallToolResult:
    return envelope({"status": "fail", "error": problem.to_dict()}, failed=True)


def envelope(body: dict[str, object], *, failed: bool) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(body))],
        structured_content=body,
        is_error=failed,
    )
