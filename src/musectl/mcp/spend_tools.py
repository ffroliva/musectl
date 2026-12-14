"""MCP tools that generate media, with quota, duplicate and path guards."""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.types import CallToolResult

from musectl.cli import Deps
from musectl.cli import image as image_cli
from musectl.cli import video as video_cli
from musectl.cli import voice as voice_cli
from musectl.domain.history import NOTHING_SENT, prompt_hash
from musectl.domain.problem import (
    MuseProblem,
    duplicate_prompt,
    invalid_input,
    spend_limit,
)
from musectl.domain.requests import is_image
from musectl.domain.speech import parse_speaker
from musectl.mcp.paths import confine
from musectl.mcp.result import answer
from musectl.mcp.server import McpSettings

DUPLICATE_WINDOW_S = 900
# The longest result deadline (video). A run with no recorded end, left by a killed
# process, blocks for at most this plus the window.
LONGEST_DEADLINE_S = 1200


@dataclass(eq=False)
class _Attempt:
    """One send of a command and prompt; ``ended`` stays None while it runs."""

    ended: datetime | None = None


class SpendTools:
    """Timing configuration for server generation tools."""

    PROGRESS_EVERY_S = 10.0


SPEND_TOOLS = frozenset(
    {"musectl_voice_tts", "musectl_generate_image", "musectl_generate_video"}
)


def register(server: MCPServer, deps: Deps, settings: McpSettings) -> None:
    """Register generation tools unless the operator disabled spending."""
    if settings.no_spend:
        return
    history = deps.history
    guarded_deps = deps
    count = 0
    count_lock = asyncio.Lock()
    # Keyed by command and prompt hash: the attempts of this process.
    attempts: dict[tuple[str, str], list[_Attempt]] = {}

    async def guarded(
        command: str, prompt: str, work: Any, ctx: Context, repeat: bool
    ) -> Any:
        nonlocal count
        key = (command, prompt_hash(prompt))
        async with count_lock:
            history.check()
            now = datetime.now(UTC)
            cutoff = now - timedelta(seconds=DUPLICATE_WINDOW_S)
            for old_key, items in list(attempts.items()):
                items[:] = [a for a in items if a.ended is None or a.ended >= cutoff]
                if not items:
                    del attempts[old_key]
            if not repeat:
                if key in attempts:
                    raise duplicate_prompt(
                        "this prompt may already have reached the muse.ai chat; "
                        "check the chat and musectl history list before continuing"
                    )
                open_cutoff = cutoff - timedelta(seconds=LONGEST_DEADLINE_S)
                for row in history.recent(cutoff, open_cutoff):
                    if (row.command, row.prompt_sha256) == key and not (
                        row.status == "fail" and row.problem_type in NOTHING_SENT
                    ):
                        raise duplicate_prompt(
                            f"run {row.id} for this prompt may already be in the muse.ai chat; "
                            "check the chat and musectl history list before continuing"
                        )
            if count >= settings.max_generations:
                raise spend_limit("this server has reached its generation limit")
            count += 1
            attempt = _Attempt()
            attempts.setdefault(key, []).append(attempt)
        refunded = False
        try:
            return await _with_progress(work(), ctx)
        except BaseException as exc:
            slug = (
                exc.problem.type.rsplit("#", 1)[-1]
                if isinstance(exc, MuseProblem)
                else None
            )
            if slug in NOTHING_SENT:
                # A refund removes only this attempt: earlier ones keep blocking.
                refunded = True
                async with count_lock:
                    count -= 1
                    items = attempts.get(key, [])
                    items.remove(attempt)
                    if not items:
                        attempts.pop(key, None)
            raise
        finally:
            if not refunded:
                attempt.ended = datetime.now(UTC)

    @server.tool(
        name="musectl_voice_tts",
        description=(
            "Generate speech and save an MP3 under the MCP root. Never call again after "
            "a timeout; check `musectl_history` first."
        ),
    )
    async def musectl_voice_tts(
        ctx: Context,
        text: str,
        voice: str | None = None,
        speakers: list[str] | None = None,
        out_file: str | None = None,
        out_dir: str | None = None,
        cost: bool = False,
        repeat: bool = False,
    ) -> CallToolResult:
        async def work() -> Any:
            if voice is not None and speakers:
                raise invalid_input("give voice or speakers, not both")
            return await voice_cli.speak(
                text,
                voice=voice,
                speakers=tuple(parse_speaker(item) for item in speakers or ()),
                out_file=_output_path(settings, out_file),
                out_dir=_output_dir(settings, out_dir, out_file),
                cost=cost,
                source="mcp",
                deps=guarded_deps,
            )

        return await _answer_guarded(
            guarded, "voice tts", text, work, ctx, repeat, tool="musectl_voice_tts"
        )

    @server.tool(
        name="musectl_generate_image",
        description=(
            "Generate an image, or edit reference images when refs are supplied. Never "
            "call again after a timeout; check `musectl_history` first."
        ),
    )
    async def musectl_generate_image(
        ctx: Context,
        prompt: str,
        refs: list[str] | None = None,
        aspect: str | None = None,
        out_file: str | None = None,
        out_dir: str | None = None,
        cost: bool = False,
        repeat: bool = False,
    ) -> CallToolResult:
        async def work() -> Any:
            paths = _references(settings, refs or ())
            return await image_cli.make_image(
                "i2i" if paths else "t2i",
                prompt,
                refs=paths,
                aspect=aspect,
                out_file=_output_path(settings, out_file),
                out_dir=_output_dir(settings, out_dir, out_file),
                cost=cost,
                source="mcp",
                deps=guarded_deps,
            )

        command = f"image {'i2i' if refs else 't2i'}"
        return await _answer_guarded(
            guarded, command, prompt, work, ctx, repeat, tool="musectl_generate_image"
        )

    @server.tool(
        name="musectl_generate_video",
        description=(
            "Generate video in t2v, i2v or r2v mode. Never call again after a timeout; "
            "check `musectl_history` first."
        ),
    )
    async def musectl_generate_video(
        ctx: Context,
        prompt: str,
        mode: str = "t2v",
        refs: list[str] | None = None,
        aspect: str | None = None,
        out_file: str | None = None,
        out_dir: str | None = None,
        cost: bool = False,
        repeat: bool = False,
    ) -> CallToolResult:
        async def work() -> Any:
            paths = _references(settings, refs or ())
            if mode not in ("t2v", "i2v", "r2v"):
                raise invalid_input("mode must be t2v, i2v, or r2v")
            if (
                (mode == "t2v" and paths)
                or (mode == "i2v" and len(paths) != 1)
                or (mode == "r2v" and not paths)
            ):
                raise invalid_input("refs do not match the selected video mode")
            return await video_cli.make_video(
                mode,
                prompt,
                refs=paths,
                aspect=aspect,
                out_file=_output_path(settings, out_file),
                out_dir=_output_dir(settings, out_dir, out_file),
                cost=cost,
                source="mcp",
                deps=guarded_deps,
            )

        command = f"video {mode}"
        return await _answer_guarded(
            guarded, command, prompt, work, ctx, repeat, tool="musectl_generate_video"
        )


async def _answer_guarded(
    guarded: Any,
    command: str,
    prompt: str,
    work: Any,
    ctx: Context,
    repeat: bool,
    *,
    tool: str,
) -> CallToolResult:
    async def call() -> Any:
        return await guarded(command, prompt, work, ctx, repeat)

    return await answer(call, tool=tool)


async def _with_progress(work: Any, ctx: Context) -> Any:
    task = asyncio.create_task(work)
    start = time.monotonic()
    try:
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=SpendTools.PROGRESS_EVERY_S)
            if not done:
                # A lost heartbeat must not cancel a generation that may be paid for;
                # CancelledError is not an Exception, so a cancelled request still stops.
                with contextlib.suppress(Exception):
                    await ctx.report_progress(
                        time.monotonic() - start, None, "Generation is still running"
                    )
        return await task
    except BaseException:
        if not task.done():
            task.cancel()
        raise


def _root(settings: McpSettings) -> Path:
    return settings.root.expanduser().resolve()


def _home() -> Path:
    from musectl.adapters.session_store import default_home

    return default_home()


def _output_path(settings: McpSettings, value: str | None) -> Path | None:
    if value is None:
        return None
    root = _root(settings)
    path = confine(root, value, home=_home())
    if path == root:  # the file would be written beside the root, as <root>.<suffix>
        raise invalid_input(
            "out_file must name a file under the MCP root, not the root"
        )
    return path


def _output_dir(
    settings: McpSettings, value: str | None, out_file: str | None
) -> Path | None:
    if out_file is not None and value is None:
        return None
    return confine(_root(settings), value or ".", home=_home())


def _references(
    settings: McpSettings, values: tuple[str, ...] | list[str]
) -> tuple[Path, ...]:
    result: list[Path] = []
    for value in values:
        path = confine(_root(settings), value, home=_home())
        if not path.is_file() or not is_image(image_cli.read_image(path).head or b""):
            raise invalid_input(
                "each reference must be a readable image under the MCP root"
            )
        result.append(path)
    return tuple(result)
