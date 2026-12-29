"""``TEXT`` or ``--text-file`` for a command that sends one text."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from musectl.domain.problem import invalid_input

_STDIN = "-"


def add_text_options(parser: argparse.ArgumentParser, what: str) -> None:
    """``TEXT`` and ``--text-file``; ``read_text`` returns the one that is given."""
    parser.add_argument("text", nargs="?", metavar="TEXT", help=what)
    # Not a Path: Path("./-") equals Path("-"), and only a bare "-" is standard input.
    parser.add_argument(
        "--text-file",
        metavar="FILE",
        help="UTF-8 file to read instead of TEXT; - reads standard input",
    )


def read_text(args: argparse.Namespace) -> str:
    """The text as if it were typed: no byte order mark, no final line end."""
    if (args.text is None) == (args.text_file is None):
        raise invalid_input("provide exactly one of TEXT or --text-file")
    if args.text is not None:
        return args.text
    try:
        text = _read_bytes(args.text_file).decode("utf-8-sig")
    except (OSError, ValueError):  # a closed stream, or not UTF-8, is a ValueError
        raise invalid_input("text file is unreadable or is not UTF-8") from None
    return text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")


def _read_bytes(source: str) -> bytes:
    if source != _STDIN:
        return Path(source).read_bytes()
    if sys.stdin is None:  # the program was started without one
        raise OSError("no standard input")
    if sys.stdin.isatty():
        raise invalid_input(
            "--text-file - reads piped text, but standard input is a terminal"
        )
    return sys.stdin.buffer.read()
