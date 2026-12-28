"""The ``musectl voice`` group and ``musectl voice tts``."""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from pathlib import Path
from typing import Literal

from musectl import configurator
from musectl.application.generate import generate
from musectl.application.timings import sidecar_path, write_timings
from musectl.cli import (
    Deps,
    Result,
    add_chat_option,
    add_repeat_option,
    require_transport,
)
from musectl.cli.generation import run_start, saved, spend_guard
from musectl.cli.voice_custom import add_custom
from musectl.cli.voice_list import add_list
from musectl.domain.conversation import parse_chat_target
from musectl.domain.custom_voice import find, speech_request
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem, invalid_input
from musectl.domain.speech import Speaker, parse_speaker
from musectl.domain.transport import Capability
from musectl.domain.word_timings import script_words


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``voice`` group."""
    voice = sub.add_parser(
        "voice", help="generate speech, list voices, name custom voices"
    )
    commands = voice.add_subparsers(dest="voice_command", required=True)
    tts = commands.add_parser("tts", help="text to speech (MP3)")
    tts.add_argument("text", nargs="?", help="what to say")
    tts.add_argument(
        "--text-file", type=Path, help="UTF-8 file to read instead of TEXT"
    )
    mode = tts.add_mutually_exclusive_group()
    mode.add_argument(
        "--voice", help="one voice for the whole text: a Muse voice or a saved one"
    )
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
    tts.add_argument(
        "--timings",
        action="store_true",
        help="write recognised word times beside the audio",
    )
    add_chat_option(tts)
    add_repeat_option(tts)
    tts.set_defaults(handler=_tts)
    model = commands.add_parser(
        "timings-model", help="download the pinned local timing model"
    )
    model.add_argument("--json", action="store_true", help="print JSON")
    model.set_defaults(offline=_timings_model)
    add_list(commands)
    add_custom(commands)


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
        timings=args.timings,
        chat=args.chat,
        repeat=args.repeat,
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
    timings: bool = False,
    chat: str = "main",
    repeat: bool = False,
    source: Literal["cli", "mcp"],
    deps: Deps,
) -> Result:
    require_transport(deps, Capability.GENERATE_AUDIO)
    target = parse_chat_target(chat)
    if out_file is not None and out_dir is not None:
        raise invalid_input("--out-file and --out-dir cannot be used together")
    names = deps.custom_voices().load() if deps.custom_voices else ()
    request = speech_request(text, voice, speakers, names)
    aligner = None
    if timings:
        aligner = deps.word_aligner or configurator.word_aligner()
        aligner.check()
        if out_file is not None and out_file.name:  # else the output check refuses
            audio = out_file if out_file.suffix else out_file.with_suffix(".mp3")
            configurator.timings_store().check(sidecar_path(audio))
    stem = f"muse-tts-{uuid.uuid4().hex[:8]}"
    output = configurator.file_output(out_file, out_dir, stem, ".mp3")

    def custom_name(given: str | None) -> str | None:
        used = find(names, given) if given is not None else None
        return used.name if used else None

    options = {
        "voice": request.voice,
        "speed": request.speed,
        "style": request.style,
        "custom_voice": custom_name(voice),
        "speakers": [
            {
                "name": s.name,
                "voice": s.voice,
                "style": s.style,
                "custom_voice": custom_name(asked.voice),
            }
            for asked, s in zip(speakers, request.speakers, strict=True)
        ],
    }
    start = time.monotonic()
    artifact = await generate(
        request.turn(target),
        gateway=deps.gateway,
        output=output,
        lock=deps.lock,
        cost=cost,
        history=deps.history,
        run=run_start(
            "voice tts", MediaKind.AUDIO, text, source, options, repeat=repeat
        ),
        guard=spend_guard(source, repeat=repeat),
    )
    measured: dict[str, object] = {}
    if aligner is not None:
        try:
            sidecar = write_timings(
                aligner,
                configurator.timings_store(),
                artifact.path,
                script_words(request),
            )
        except MuseProblem as exc:  # --json then carries the record of the run
            exc.run, exc.chat = artifact.run, artifact.chat
            raise
        measured["timings_path"] = str(sidecar)
    return saved(artifact, target, time.monotonic() - start, cost, measured)


def _timings_model(args: argparse.Namespace) -> Result:
    target, size, source = configurator.timings_model_to_download()
    if not size:
        return Result(
            {"status": "ok", "path": str(target)}, f"already installed: {target}"
        )
    if not args.json:
        print(f"Downloading {size / 1e6:.0f} MB from {source}", file=sys.stderr)
    target = configurator.install_timings_model()
    return Result({"status": "ok", "path": str(target)}, str(target))
