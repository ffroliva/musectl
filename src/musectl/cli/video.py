"""``musectl video t2v``, ``i2v`` and ``r2v``."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Literal, cast

from musectl.cli import Deps, Result, add_chat_option, add_repeat_option
from musectl.cli.advice import I2V_ASPECT_REFUSAL
from musectl.cli.image import read_image, save_media
from musectl.domain.media import MediaKind
from musectl.domain.problem import invalid_input
from musectl.domain.requests import ASPECTS, MediaRequest, Mode, is_image


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``video`` group."""
    video = sub.add_parser("video", help="generate video clips")
    commands = video.add_subparsers(dest="video_command", required=True)

    t2v = commands.add_parser("t2v", help="text to video")
    t2v.add_argument("prompt", help="what happens in the clip")
    t2v.set_defaults(handler=_generate)

    # No --aspect: Muse followed the first frame's ratio, so it is not proven.
    i2v = commands.add_parser("i2v", help="animate an image")
    i2v.add_argument("image", nargs="?", metavar="IMAGE", help="picture to animate")
    i2v.add_argument("prompt", nargs="?", metavar="PROMPT", help="how it moves")
    i2v.add_argument(
        "--initial-frame", type=Path, metavar="FILE", help="IMAGE, given as an option"
    )
    i2v.set_defaults(handler=_i2v)

    r2v = commands.add_parser("r2v", help="video featuring reference images")
    r2v.add_argument("prompt", help="what happens in the clip")
    r2v.add_argument(
        "--ref",
        action="append",
        type=Path,
        required=True,
        help="reference image; repeat for more",
    )
    r2v.set_defaults(handler=_generate)

    for leaf in (t2v, r2v):
        leaf.add_argument(
            "--aspect", choices=ASPECTS[MediaKind.VIDEO], help="shape of the clip"
        )
    for leaf in (t2v, i2v, r2v):
        destination = leaf.add_mutually_exclusive_group()
        destination.add_argument(
            "--out-dir", type=Path, metavar="DIR", help="directory to save in"
        )
        destination.add_argument("--out-file", type=Path, help="exact file to write")
        leaf.add_argument("--json", action="store_true", help="print JSON")
        leaf.add_argument(
            "--cost", action="store_true", help="measure usage percentage"
        )
        add_chat_option(leaf)
        add_repeat_option(leaf)


async def _generate(args: argparse.Namespace, deps: Deps) -> Result:
    return await make_video(
        args.video_command,
        args.prompt,
        refs=tuple(args.ref) if args.video_command == "r2v" else (),
        aspect=args.aspect,
        out_file=args.out_file,
        out_dir=args.out_dir,
        cost=args.cost,
        chat=args.chat,
        repeat=args.repeat,
        source="cli",
        deps=deps,
    )


async def make_video(
    command: Literal["t2v", "i2v", "r2v"],
    prompt: str,
    *,
    refs: tuple[Path, ...],
    aspect: str | None,
    out_file: Path | None,
    out_dir: Path | None,
    cost: bool,
    chat: str = "main",
    repeat: bool = False,
    source: Literal["cli", "mcp"],
    deps: Deps,
) -> Result:
    if command not in ("t2v", "i2v", "r2v"):
        raise invalid_input(f"unsupported video command: {command}")
    if out_file is not None and out_dir is not None:
        raise invalid_input("--out-file and --out-dir cannot be used together")
    if command == "i2v" and aspect is not None:
        raise invalid_input(I2V_ASPECT_REFUSAL)
    if deps.transport == "noise":
        _check_direct_options(command, refs, cost, chat)
    mode = cast(Mode, {"t2v": "text", "i2v": "animate", "r2v": "reference"}[command])
    images = tuple(map(read_image, refs))
    request = MediaRequest(MediaKind.VIDEO, prompt, mode, aspect, images)
    args = argparse.Namespace(
        out_file=out_file, out_dir=out_dir, cost=cost, chat=chat, repeat=repeat
    )
    return await save_media(request, command, args, deps, source=source)


def _check_direct_options(
    command: str, refs: tuple[Path, ...], cost: bool, chat: str
) -> None:
    if command != "t2v" or refs or cost or chat == "new":
        raise invalid_input(
            "video over Noise requires t2v in an existing chat without references "
            "or --cost; use --transport browser for other options"
        )


def _is_image_file(value: str) -> bool:
    # os.path, not Path: a long prompt is not a path and must not raise.
    return os.path.isfile(value) and is_image(read_image(Path(value)).head or b"")


async def _i2v(args: argparse.Namespace, deps: Deps) -> Result:
    image, prompt = args.image, args.prompt
    if args.initial_frame is not None and deps.transport != "noise":
        if prompt is not None or (image is not None and _is_image_file(image)):
            raise invalid_input("give the image as IMAGE or --initial-frame, not both")
        # With the flag, the only positional is the prompt.
        image, prompt = args.initial_frame, args.image
    files = () if image is None else (Path(image),)
    return await make_video(
        "i2v",
        prompt or "",
        refs=files,
        aspect=None,
        out_file=args.out_file,
        out_dir=args.out_dir,
        cost=args.cost,
        chat=args.chat,
        repeat=args.repeat,
        source="cli",
        deps=deps,
    )
