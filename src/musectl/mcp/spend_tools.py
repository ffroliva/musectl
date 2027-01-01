"""MCP tools that generate media, with quota, duplicate and path guards."""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.types import CallToolResult

from musectl.application.ports import History
from musectl.cli import Deps, check_direct
from musectl.cli import image as image_cli
from musectl.cli import video as video_cli
from musectl.cli import voice as voice_cli
from musectl.domain.guards import (
    DUPLICATE_WINDOW_S,
    LONGEST_DEADLINE_S,
    may_have_been_sent,
)
from musectl.domain.history import NOTHING_SENT, prompt_hash
from musectl.domain.problem import (
    LimitRefused,
    MuseProblem,
    NotSent,
    duplicate_prompt,
    invalid_input,
    no_media,
    spend_limit,
)
from musectl.domain.requests import is_image
from musectl.domain.speech import parse_speaker
from musectl.domain.transport import Capability
from musectl.mcp.paths import confine
from musectl.mcp.result import answer
from musectl.mcp.server import CONTENT_WARNING, McpSettings, OptionalText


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
    guarded = _for_an_agent(_SpendGuard(deps.history, settings.max_generations).run)
    guarded_deps = deps
    if settings.no_content_reads:
        guarded = _without_reply(guarded)

    @server.tool(
        name="musectl_voice_tts",
        description=(
            "Generate speech and save an MP3 under the MCP root. A voice is a Muse voice "
            "or a custom voice made with `musectl voice custom create`. `chat` is main (default), "
            "new (a new side chat) or a conversation id. Never call again after "
            "a timeout; check `musectl_history` first."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_voice_tts(
        ctx: Context,
        text: str,
        voice: OptionalText = None,
        speakers: list[str] | None = None,
        out_file: OptionalText = None,
        out_dir: OptionalText = None,
        cost: bool = False,
        repeat: bool = False,
        chat: str = "main",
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
                chat=chat,
                repeat=repeat,
                source="mcp",
                deps=guarded_deps,
            )

        return await _answer_guarded(
            guarded, "voice tts", text, work, ctx, repeat, tool="musectl_voice_tts"
        )

    @server.tool(
        name="musectl_generate_image",
        description=(
            "Generate an image, or edit reference images when refs are supplied. `chat` "
            "is main (default), new (a new side chat) or a conversation id. Never "
            "call again after a timeout; check `musectl_history` first."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_generate_image(
        ctx: Context,
        prompt: str,
        refs: list[str] | None = None,
        aspect: OptionalText = None,
        out_file: OptionalText = None,
        out_dir: OptionalText = None,
        cost: bool = False,
        repeat: bool = False,
        chat: str = "main",
    ) -> CallToolResult:
        async def work() -> Any:
            check_direct(
                guarded_deps,
                Capability.GENERATE_IMAGE,
                attachments=bool(refs),
                cost=cost,
                chat=chat,
            )
            paths = _references(settings, refs or ())
            return await image_cli.make_image(
                "i2i" if paths else "t2i",
                prompt,
                refs=paths,
                aspect=aspect,
                out_file=_output_path(settings, out_file),
                out_dir=_output_dir(settings, out_dir, out_file),
                cost=cost,
                chat=chat,
                repeat=repeat,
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
            "Generate video in t2v, i2v or r2v mode. `chat` is main (default), new (a "
            "new side chat) or a conversation id. Never call again after a timeout; "
            "check `musectl_history` first."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_generate_video(
        ctx: Context,
        prompt: str,
        mode: str = "t2v",
        refs: list[str] | None = None,
        aspect: OptionalText = None,
        out_file: OptionalText = None,
        out_dir: OptionalText = None,
        cost: bool = False,
        repeat: bool = False,
        chat: str = "main",
    ) -> CallToolResult:
        async def work() -> Any:
            check_direct(
                guarded_deps,
                Capability.GENERATE_VIDEO,
                attachments=bool(refs) or mode in ("i2v", "r2v"),
                cost=cost,
                chat=chat,
            )
            paths = _references(settings, refs or ())
            return await video_cli.make_video(
                _video_mode(mode, paths),
                prompt,
                refs=paths,
                aspect=aspect,
                out_file=_output_path(settings, out_file),
                out_dir=_output_dir(settings, out_dir, out_file),
                cost=cost,
                chat=chat,
                repeat=repeat,
                source="mcp",
                deps=guarded_deps,
            )

        command = f"video {mode}"
        return await _answer_guarded(
            guarded, command, prompt, work, ctx, repeat, tool="musectl_generate_video"
        )


ASK_THE_PERSON = (
    "Do not try again and do not work around this. Tell the person, who can check the "
    "chat and `musectl_history`: only they may change a limit, delete the history or "
    "allow a repeat."
)


def _for_an_agent(guarded: Any) -> Any:
    """``guarded``, whose refusals never tell the agent how to lift a limit."""

    async def run(*args: Any) -> Any:
        try:
            return await guarded(*args)
        except LimitRefused as exc:
            exc.problem = replace(exc.problem, remediation=ASK_THE_PERSON)
            raise

    return run


def _without_reply(guarded: Any) -> Any:
    """``guarded``, with Muse's reply left out of a ``no-media`` error."""

    async def run(*args: Any) -> Any:
        try:
            return await guarded(*args)
        except MuseProblem as exc:
            if exc.problem.type.endswith("#" + no_media.slug):
                # The whole detail: the reply is in it, with any usage figures after it.
                exc.problem = replace(
                    exc.problem,
                    detail="Muse's reply is withheld (--no-content-reads); ask the "
                    "person to check the chat.",
                    remediation="Check `musectl credits`, and ask the person to "
                    "check the chat.",
                )
            raise

    return run


class _SpendGuard:
    """Admits a generation only within the limit and when it is not a repeat."""

    def __init__(self, history: History, max_generations: int) -> None:
        self._history = history
        self._max = max_generations
        self._count = 0
        self._lock = asyncio.Lock()
        # Keyed by command and prompt hash: the attempts of this process.
        self._attempts: dict[tuple[str, str], list[_Attempt]] = {}

    async def run(
        self, command: str, prompt: str, work: Any, ctx: Context, repeat: bool
    ) -> Any:
        key = (command, prompt_hash(prompt))
        async with self._lock:
            attempt = self._admit(key, repeat)
        refunded = False
        try:
            return await _with_progress(work(), ctx)
        except BaseException as exc:
            slug = (
                exc.problem.type.rsplit("#", 1)[-1]
                if isinstance(exc, MuseProblem)
                else None
            )
            if slug in NOTHING_SENT or isinstance(exc, NotSent):
                refunded = True
                async with self._lock:
                    self._refund(key, attempt)
            raise
        finally:
            if not refunded:
                attempt.ended = datetime.now(UTC)

    def _admit(self, key: tuple[str, str], repeat: bool) -> _Attempt:
        """Count a new attempt at ``key``, or refuse it; call under the lock."""
        self._history.check()
        cutoff = datetime.now(UTC) - timedelta(seconds=DUPLICATE_WINDOW_S)
        self._forget_before(cutoff)
        if not repeat:
            self._refuse_repeat(key, cutoff)
        if self._count >= self._max:
            raise spend_limit.refused("this server has reached its generation limit")
        self._count += 1
        attempt = _Attempt()
        self._attempts.setdefault(key, []).append(attempt)
        return attempt

    def _forget_before(self, cutoff: datetime) -> None:
        """Drop the attempts that ended before ``cutoff``."""
        self._attempts = {
            key: kept
            for key, items in self._attempts.items()
            if (kept := [a for a in items if a.ended is None or a.ended >= cutoff])
        }

    def _refuse_repeat(self, key: tuple[str, str], cutoff: datetime) -> None:
        """Refuse ``key`` if this process or the run history sent it recently."""
        if key in self._attempts:
            raise duplicate_prompt.refused(
                "this prompt may already have reached the muse.ai chat"
            )
        open_cutoff = cutoff - timedelta(seconds=LONGEST_DEADLINE_S)
        for row in self._history.recent(cutoff, open_cutoff):
            if row.profile is not None:  # the shared guard decides on other profiles
                continue
            if (row.command, row.prompt_sha256) == key and may_have_been_sent(row):
                raise duplicate_prompt.refused(
                    f"run {row.id} for this prompt may already be in the muse.ai chat"
                )

    def _refund(self, key: tuple[str, str], attempt: _Attempt) -> None:
        """Uncount an attempt that sent nothing; earlier ones keep blocking."""
        self._count -= 1
        items = self._attempts.get(key, [])
        items.remove(attempt)
        if not items:
            self._attempts.pop(key, None)


def _video_mode(mode: str, paths: tuple[Path, ...]) -> Literal["t2v", "i2v", "r2v"]:
    """``mode``, refused if unknown or if it cannot take the references."""
    if mode not in ("t2v", "i2v", "r2v"):
        raise invalid_input("mode must be t2v, i2v, or r2v")
    if (
        (mode == "t2v" and paths)
        or (mode == "i2v" and len(paths) != 1)
        or (mode == "r2v" and not paths)
    ):
        raise invalid_input("refs do not match the selected video mode")
    return mode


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
    from musectl import configurator

    return configurator.home()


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
