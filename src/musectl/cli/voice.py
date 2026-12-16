"""``musectl voice tts`` and ``musectl voice list``."""

from __future__ import annotations

import argparse
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Literal

from musectl import configurator
from musectl.application.generate import generate
from musectl.cli import (
    Deps,
    Result,
    add_chat_option,
    chat_report,
    report_usage_failure,
    require_transport,
)
from musectl.cli.voice_list import add_list
from musectl.domain.conversation import parse_chat_target
from musectl.domain.history import RunStart
from musectl.domain.media import MediaKind
from musectl.domain.problem import invalid_input
from musectl.domain.speech import Speaker, SpeechRequest, parse_speaker
from musectl.domain.transport import Capability
from musectl.domain.usage import percent


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``voice`` group."""
    voice = sub.add_parser("voice", help="generate speech and list voices")
    commands = voice.add_subparsers(dest="voice_command", required=True)
    tts = commands.add_parser("tts", help="text to speech (MP3)")
    tts.add_argument("text", nargs="?", help="what to say")
    tts.add_argument(
        "--text-file", type=Path, help="UTF-8 file to read instead of TEXT"
    )
    mode = tts.add_mutually_exclusive_group()
    mode.add_argument("--voice", help="one voice for the whole text")
    mode.add_argument(
        "--speaker",
        action="append",
        default=[],
        help="Name=Voice; repeat for each speaker of a dialogue",
    )
    destination = tts.add_mutually_exclusive_group()
    destination.add_argument("--out-file", type=Path, help="exact .mp3 file to write")
    destination.add_argument("--out-dir", type=Path, help="directory to save in")
    tts.add_argument("--json", action="store_true", help="print JSON")
    tts.add_argument("--cost", action="store_true", help="measure usage percentage")
    add_chat_option(tts)
    tts.set_defaults(handler=_tts)
    add_list(commands)


async def _tts(args: argparse.Namespace, deps: Deps) -> Result:
    if (args.text is None) == (args.text_file is None):
        raise invalid_input("provide exactly one of TEXT or --text-file")
    if args.text_file is not None:
        try:
            text = args.text_file.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            raise invalid_input("text file is unreadable or is not UTF-8") from None
    else:
        text = args.text
    speakers = tuple(parse_speaker(value) for value in args.speaker)
    return await speak(
        text,
        voice=args.voice,
        speakers=speakers,
        out_file=args.out_file,
        out_dir=args.out_dir,
        cost=args.cost,
        chat=args.chat,
        source="cli",
        deps=deps,
    )


async def speak(
    text: str,
    *,
    voice: str | None,
    speakers: tuple[Speaker, ...],
    out_file: Path | None,
    out_dir: Path | None,
    cost: bool,
    chat: str = "main",
    source: Literal["cli", "mcp"],
    deps: Deps,
) -> Result:
    require_transport(deps, Capability.GENERATE_AUDIO)
    target = parse_chat_target(chat)
    if out_file is not None and out_dir is not None:
        raise invalid_input("--out-file and --out-dir cannot be used together")
    request = SpeechRequest(text, voice=voice, speakers=speakers)
    stem = f"muse-tts-{uuid.uuid4().hex[:8]}"
    output = configurator.file_output(out_file, out_dir, stem, ".mp3")
    start = time.monotonic()
    artifact = await generate(
        replace(request.turn(), chat=target),
        gateway=deps.gateway,
        output=output,
        lock=deps.lock,
        cost=cost,
        history=deps.history,
        run=RunStart("voice tts", MediaKind.AUDIO, text, source),
    )
    elapsed = time.monotonic() - start
    values = {
        "status": "ok",
        "path": str(artifact.path),
        "bytes": artifact.size,
        "format": artifact.format,
        "elapsed_seconds": elapsed,
    }
    values["chat"], chat_line = chat_report(target, artifact.chat)
    if cost:
        values["usage_before_percent"] = artifact.usage_before
        values["usage_after_percent"] = artifact.usage_after
        report_usage_failure(artifact.usage_after)
    text = str(artifact.path) + chat_line
    if cost:
        text += (
            f"\nUsage before: {percent(artifact.usage_before)}; "
            f"after: {percent(artifact.usage_after)}"
        )
    return Result(
        values,
        text,
    )
