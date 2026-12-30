"""``musectl voice custom create``, ``list`` and ``delete``: voices the user names."""

from __future__ import annotations

import argparse
from dataclasses import asdict

from musectl import configurator
from musectl.cli import Result
from musectl.domain.custom_voice import NAME_MAX, CustomVoice, add, remove
from musectl.domain.problem import invalid_input
from musectl.domain.speech import DEFAULT_SPEED, SPEED_MAX, STYLE_MAX

_JSON_HELP = "print JSON"


def add_custom(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``custom`` to the ``voice`` group; none of its commands contacts Muse."""
    group = commands.add_parser("custom", help="create, list and delete custom voices")
    commands = group.add_subparsers(dest="custom_command", required=True)
    create = commands.add_parser(
        "create", help="name a voice with its speed and style, for voice tts"
    )
    create.add_argument(
        "name", metavar="NAME", help=f"the new name, 1 to {NAME_MAX} characters"
    )
    create.add_argument(
        "--voice",
        required=True,
        metavar="BASE",
        help="the Muse voice it uses: a name from `musectl voice list`",
    )
    create.add_argument(
        "--speed",
        type=int,
        default=DEFAULT_SPEED,
        help=f"1 to {SPEED_MAX}; {DEFAULT_SPEED} is the normal speed (default)",
    )
    create.add_argument(
        "--style",
        help=f"how it speaks, up to {STYLE_MAX} characters, for example 'deep, calm'",
    )
    create.add_argument(
        "--replace",
        action="store_true",
        help="overwrite the custom voice with this name",
    )
    create.add_argument("--json", action="store_true", help=_JSON_HELP)
    create.set_defaults(offline=_create)
    listing = commands.add_parser("list", help="list the custom voices")
    listing.add_argument("--json", action="store_true", help=_JSON_HELP)
    listing.set_defaults(offline=_list)
    delete = commands.add_parser("delete", help="delete a custom voice")
    delete.add_argument(
        "name", metavar="NAME", help="a name from `musectl voice custom list`"
    )
    delete.add_argument("--json", action="store_true", help=_JSON_HELP)
    delete.set_defaults(offline=_delete)


def _create(args: argparse.Namespace) -> Result:
    style = args.style.strip() if args.style is not None else None
    new = CustomVoice(args.name.strip(), args.voice.strip(), args.speed, style)
    catalog = configurator.voice_store().load()
    if catalog is None:
        raise invalid_input(
            "there is no local voice list; run `musectl voice list` first"
        )
    store = configurator.custom_voice_store()
    names = (v.name for v in catalog.voices)
    store.save(add(store.load(), new, names, replace=args.replace))
    return Result({"status": "ok", **asdict(new)}, f"Created {_line(new)}")


def _list(args: argparse.Namespace) -> Result:
    voices = configurator.custom_voice_store().load()
    text = "\n".join(map(_line, voices)) or (
        "No custom voices. `musectl voice custom create` adds one."
    )
    return Result({"voices": [asdict(v) for v in voices]}, text)


def _delete(args: argparse.Namespace) -> Result:
    store = configurator.custom_voice_store()
    store.save(remove(store.load(), args.name))
    return Result(
        {"status": "ok", "name": args.name.strip()}, f"Deleted {args.name.strip()}"
    )


def _line(v: CustomVoice) -> str:
    style = f", {v.style}" if v.style else ""
    return f"{v.name}  [{v.voice}, speed {v.speed}{style}]"
