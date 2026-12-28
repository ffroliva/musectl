"""``musectl demo``: a bundled sample in place of a generation."""

from __future__ import annotations

import argparse
from pathlib import Path

from musectl import configurator, demo
from musectl.cli import Result


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``demo``."""
    leaf = sub.add_parser(
        "demo", help="save a bundled sample; needs no account and spends no quota"
    )
    leaf.add_argument("kind", choices=demo.SAMPLES, help="the media to save")
    destination = leaf.add_mutually_exclusive_group()
    destination.add_argument(
        "--out-dir", type=Path, metavar="DIR", help="directory to save in"
    )
    destination.add_argument("--out-file", type=Path, help="exact file to write")
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(offline=_demo)  # needs no gateway


def _demo(args: argparse.Namespace) -> Result:
    sample = demo.SAMPLES[args.kind]
    done = demo.demo(
        sample,
        configurator.file_output(
            args.out_file, args.out_dir, f"demo-{args.kind}", sample.suffix
        ),
    )
    data: dict[str, object] = {
        "status": "ok",
        "sample": True,
        "path": str(done.path),
        "bytes": done.size,
        "format": done.format,
        "command": done.command,
        "reduced": sample.reduced,
    }
    if done.info is not None:
        data["width"] = done.info.width
        data["height"] = done.info.height
        data["duration_seconds"] = done.info.duration_seconds
    text = (
        f"{done.path}\nBundled sample, nothing was generated. Made with: {done.command}"
    )
    if sample.reduced:
        text += "\nThis is a smaller copy; Muse returns a larger file."
    return Result(data, text)
