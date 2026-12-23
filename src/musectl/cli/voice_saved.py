"""``musectl voice save``, ``voice saved`` and ``voice forget``: voices the user names."""

from __future__ import annotations

import argparse
from dataclasses import asdict

from musectl import configurator
from musectl.cli import Result
from musectl.domain.problem import invalid_input
from musectl.domain.saved_voice import NAME_MAX, SavedVoice, add, remove
from musectl.domain.speech import DEFAULT_SPEED, SPEED_MAX, STYLE_MAX


def add_saved(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the saved-voice commands to the ``voice`` group; none contacts Muse."""
    save = commands.add_parser(
        "save", help="name a voice with its speed and style, for voice tts"
    )
    save.add_argument(
        "name", metavar="NAME", help=f"the new name, 1 to {NAME_MAX} characters"
    )
    save.add_argument(
        "--voice",
        required=True,
        metavar="BASE",
        help="the Muse voice it uses: a name from `musectl voice list`",
    )
    save.add_argument(
        "--speed",
        type=int,
        default=DEFAULT_SPEED,
        help=f"1 to {SPEED_MAX}; {DEFAULT_SPEED} is the normal speed (default)",
    )
    save.add_argument(
        "--style",
        help=f"how it speaks, up to {STYLE_MAX} characters, for example 'deep, calm'",
    )
    save.add_argument(
        "--replace", action="store_true", help="overwrite a voice saved with this name"
    )
    save.add_argument("--json", action="store_true", help="print JSON")
    save.set_defaults(offline=_save)
    saved = commands.add_parser("saved", help="list the saved voices")
    saved.add_argument("--json", action="store_true", help="print JSON")
    saved.set_defaults(offline=_saved)
    forget = commands.add_parser("forget", help="remove a saved voice")
    forget.add_argument(
        "name", metavar="NAME", help="a name from `musectl voice saved`"
    )
    forget.add_argument("--json", action="store_true", help="print JSON")
    forget.set_defaults(offline=_forget)


def _save(args: argparse.Namespace) -> Result:
    style = args.style.strip() if args.style is not None else None
    new = SavedVoice(args.name.strip(), args.voice.strip(), args.speed, style)
    catalog = configurator.voice_store().load()
    if catalog is None:
        raise invalid_input(
            "there is no local voice list; run `musectl voice list` first"
        )
    store = configurator.saved_voice_store()
    names = (v.name for v in catalog.voices)
    store.save(add(store.load(), new, names, replace=args.replace))
    return Result({"status": "ok", **asdict(new)}, f"Saved {_line(new)}")


def _saved(args: argparse.Namespace) -> Result:
    voices = configurator.saved_voice_store().load()
    text = "\n".join(map(_line, voices)) or (
        "No saved voices. `musectl voice save` adds one."
    )
    return Result({"voices": [asdict(v) for v in voices]}, text)


def _forget(args: argparse.Namespace) -> Result:
    store = configurator.saved_voice_store()
    store.save(remove(store.load(), args.name))
    return Result(
        {"status": "ok", "name": args.name.strip()}, f"Forgot {args.name.strip()}"
    )


def _line(v: SavedVoice) -> str:
    style = f", {v.style}" if v.style else ""
    return f"{v.name}  [{v.voice}, speed {v.speed}{style}]"
