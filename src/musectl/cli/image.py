"""``musectl image t2i`` and ``i2i``."""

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
from musectl.domain.conversation import parse_chat_target
from musectl.domain.history import RunStart
from musectl.domain.media import MediaKind
from musectl.domain.problem import invalid_input
from musectl.domain.requests import (
    ASPECTS,
    HEAD_BYTES,
    ImageFile,
    MediaRequest,
)
from musectl.domain.transport import Capability
from musectl.domain.usage import percent

_SUFFIX = {MediaKind.IMAGE: ".webp", MediaKind.VIDEO: ".mp4"}


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``image`` group."""
    image = sub.add_parser("image", help="generate or edit images")
    commands = image.add_subparsers(dest="image_command", required=True)
    for name, summary in (
        ("t2i", "text to image"),
        ("i2i", "edit reference images as the prompt says"),
    ):
        leaf = commands.add_parser(name, help=summary)
        leaf.add_argument("prompt", help="what to draw or change")
        if name == "i2i":
            leaf.add_argument(
                "--ref",
                action="append",
                type=Path,
                required=True,
                help="source image; repeat for more",
            )
        leaf.add_argument(
            "--aspect", choices=ASPECTS[MediaKind.IMAGE], help="shape of the image"
        )
        destination = leaf.add_mutually_exclusive_group()
        destination.add_argument(
            "--out-dir",
            "--out",
            dest="out_dir",
            type=Path,
            metavar="DIR",
            help="directory to save in (default: current directory)",
        )
        destination.add_argument("--out-file", type=Path, help="exact file to write")
        leaf.add_argument("--json", action="store_true", help="print JSON")
        leaf.add_argument(
            "--cost", action="store_true", help="measure usage percentage"
        )
        add_chat_option(leaf)
        leaf.set_defaults(handler=_image)


def read_image(path: Path) -> ImageFile:
    """``path`` with the bytes its format is judged by."""
    try:
        with path.open("rb") as stream:
            return ImageFile(path, stream.read(HEAD_BYTES))
    except OSError:
        return ImageFile(path, None)


async def _image(args: argparse.Namespace, deps: Deps) -> Result:
    return await make_image(
        args.image_command,
        args.prompt,
        refs=tuple(args.ref) if args.image_command == "i2i" else (),
        aspect=args.aspect,
        out_file=args.out_file,
        out_dir=args.out_dir,
        cost=args.cost,
        chat=args.chat,
        source="cli",
        deps=deps,
    )


async def make_image(
    command: Literal["t2i", "i2i"],
    prompt: str,
    *,
    refs: tuple[Path, ...],
    aspect: str | None,
    out_file: Path | None,
    out_dir: Path | None,
    cost: bool,
    chat: str = "main",
    source: Literal["cli", "mcp"],
    deps: Deps,
) -> Result:
    if command not in ("t2i", "i2i"):
        raise invalid_input(f"unsupported image command: {command}")
    if out_file is not None and out_dir is not None:
        raise invalid_input("--out-file and --out-dir cannot be used together")
    mode = "edit" if command == "i2i" else "text"
    images = tuple(map(read_image, refs))
    request = MediaRequest(MediaKind.IMAGE, prompt, mode, aspect, images)
    args = argparse.Namespace(out_file=out_file, out_dir=out_dir, cost=cost, chat=chat)
    return await save_media(request, command, args, deps, source=source)


async def save_media(
    request: MediaRequest,
    command: str,
    args: argparse.Namespace,
    deps: Deps,
    *,
    source: Literal["cli", "mcp"] = "cli",
) -> Result:
    """Generate an image or video for ``command`` and report the saved file."""
    target = parse_chat_target(args.chat)
    require_transport(
        deps,
        Capability.GENERATE_IMAGE
        if request.kind is MediaKind.IMAGE
        else Capability.GENERATE_VIDEO,
    )
    stem = f"muse-{command}-{uuid.uuid4().hex[:8]}"
    output = configurator.file_output(
        args.out_file, args.out_dir, stem, _SUFFIX[request.kind]
    )
    start = time.monotonic()
    artifact = await generate(
        replace(request.turn(), chat=target),
        gateway=deps.gateway,
        output=output,
        lock=deps.lock,
        aspect=request.aspect,
        cost=args.cost,
        history=deps.history,
        run=RunStart(
            f"{request.kind.value} {command}", request.kind, request.prompt, source
        ),
    )
    elapsed = time.monotonic() - start
    assert artifact.info is not None  # noqa: S101
    values = {
        "status": "ok",
        "path": str(artifact.path),
        "bytes": artifact.size,
        "format": artifact.format,
        "width": artifact.info.width,
        "height": artifact.info.height,
        "duration_seconds": artifact.info.duration_seconds,
        "elapsed_seconds": elapsed,
    }
    values["chat"], chat_line = chat_report(target, artifact.chat)
    if args.cost:
        values["usage_before_percent"] = artifact.usage_before
        values["usage_after_percent"] = artifact.usage_after
        report_usage_failure(artifact.usage_after)
    text = str(artifact.path) + chat_line
    if args.cost:
        text += (
            f"\nUsage before: {percent(artifact.usage_before)}; "
            f"after: {percent(artifact.usage_after)}"
        )
    return Result(
        values,
        text,
    )
