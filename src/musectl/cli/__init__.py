"""musectl command line: one module per command group.

A group module has ``register(subparsers)``; its own subparsers are
``required=True``, and each leaf parser sets ``handler`` to
``async (args, deps) -> Result`` and takes ``--json``. A leaf that needs no
gateway sets ``offline`` to ``(args) -> Result`` instead.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from importlib.metadata import version
from typing import NoReturn

from musectl.application.ports import History, Lock, MuseGateway
from musectl.cli.advice import EXAMPLES, advise
from musectl.domain.problem import (
    MuseProblem,
    ProblemDetails,
    interrupted,
    invalid_input,
    unexpected,
)


@dataclass(frozen=True)
class Deps:
    gateway: MuseGateway
    lock: Callable[[], Lock]
    history: History


@dataclass(frozen=True)
class Result:
    data: dict[str, object]  # printed with --json
    text: str  # printed without it
    exit_code: int = 0


def report_usage_failure(after: int | None) -> None:
    """Warn when the post-generation usage reading is unavailable."""
    if after is None:
        print("could not read usage after generation", file=sys.stderr)


class _UsageError(Exception):
    def __init__(self, parser: argparse.ArgumentParser, message: str) -> None:
        super().__init__(message)
        self.parser = parser
        self.message = message


class _Parser(argparse.ArgumentParser):
    """Raises instead of exiting; subparsers inherit this class."""

    def error(self, message: str) -> NoReturn:
        raise _UsageError(self, message)


def build_parser() -> argparse.ArgumentParser:
    """The whole command tree; imports no adapter."""
    from musectl.cli import auth, credits, docs, history, image, mcp, video, voice

    parser = _Parser(
        prog="musectl",
        description="Generate speech, images and video with Meta Muse.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"musectl {version('musectl')}",
        help="print the version and exit",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for group in (auth, credits, voice, image, video, docs, history, mcp):
        group.register(sub)
    _add_examples(parser, "")
    return parser


def _add_examples(parser: argparse.ArgumentParser, path: str) -> None:
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if not groups:
        parser.epilog = f"example: {EXAMPLES[path]}"
        # Argparse would otherwise wrap the command across lines.
        parser.formatter_class = argparse.RawDescriptionHelpFormatter
    for group in groups:
        for name, child in group.choices.items():
            _add_examples(child, f"{path} {name}".strip())


def run(argv: Sequence[str], deps: Deps | Callable[[], Deps]) -> int:
    """Run one command; ``deps`` may be a factory, called only if it is needed."""
    # A saved path the console cannot encode must not fail a run already paid for.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")

    if argv[:1] == ["documentation"]:
        argv = ["docs", *argv[1:]]
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except _UsageError as exc:
        return _usage_failure(parser, argv, exc)
    as_json = getattr(args, "json", False)

    try:
        offline = getattr(args, "offline", None)
        if offline is not None:
            result: Result = offline(args)
        else:
            if not isinstance(deps, Deps):
                deps = deps()
            result = asyncio.run(args.handler(args, deps))
    except MuseProblem as exc:
        return _fail(exc.problem, as_json)
    except KeyboardInterrupt:
        return _fail(
            interrupted("interrupted before the command finished").problem, as_json
        )
    except Exception as exc:  # noqa: BLE001 - last line of defence
        # Only the class name: a browser error message can carry session URLs.
        return _fail(unexpected(type(exc).__name__).problem, as_json)

    print(json.dumps(result.data) if as_json else result.text)
    return result.exit_code


def _usage_failure(
    parser: argparse.ArgumentParser, argv: Sequence[str], exc: _UsageError
) -> int:
    """Argparse's own message, or with --json a problem, plus what to type instead."""
    advice = advise(parser, argv)
    if "--json" not in argv:
        exc.parser.print_usage(sys.stderr)
        lines = [f"{exc.parser.prog}: error: {exc.message}", advice]
        exc.parser.exit(2, "".join(f"{line}\n" for line in lines if line))
    problem = invalid_input(exc.message).problem
    if advice:
        problem = replace(problem, remediation=advice)
    return _fail(problem, True)


def _fail(problem: ProblemDetails, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"status": "fail", "error": problem.to_dict()}))
    else:
        print(json.dumps(problem.to_dict()), file=sys.stderr)
    return problem.exit_code


def _default_deps() -> Deps:
    from musectl.adapters.history_sqlite import SqliteHistory, history_policy
    from musectl.adapters.lock import FileLock
    from musectl.adapters.muse_web import PlaywrightGateway
    from musectl.adapters.session_store import SessionStore, default_home

    store = SessionStore(default_home())
    return Deps(
        PlaywrightGateway(store),
        lambda: FileLock(store.lock_path),
        SqliteHistory(store.home / "history.db", history_policy()),
    )


def main() -> int:
    return run(sys.argv[1:], _default_deps)
