"""musectl command line: one module per command group.

A group module has ``register(subparsers)``; its own subparsers are
``required=True``, and each leaf parser sets ``handler`` to
``(args, deps) -> Result`` (synchronous or ``async``) and takes ``--json``. A
leaf that needs no gateway sets ``offline`` to ``(args) -> Result`` instead.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import io
import json
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass, replace
from importlib.metadata import version
from typing import Literal, NoReturn

from musectl import configurator
from musectl.application.ports import MediaGeneratorPort
from musectl.cli.advice import EXAMPLES, TRANSPORTS, advise
from musectl.configurator import Deps as Deps  # every command module imports it here
from musectl.domain.conversation import ChatChoice, ChatTarget, ConversationId
from musectl.domain.generation_record import failure_body
from musectl.domain.problem import (
    PROBLEM_BASE,
    MuseProblem,
    ProblemDetails,
    capture_failed,
    interrupted,
    invalid_input,
    unexpected,
)
from musectl.domain.transport import Capability, Engine, Transport, engines_for


def require_transport(deps: Deps, capability: Capability) -> None:
    """Refuse (exit 2) before anything is sent when ``--transport`` cannot run it."""
    engines_for(capability, Transport(deps.transport), source=transport_source(deps))


def confirm(
    args: argparse.Namespace, question: str, *, unasked: str, declined: str
) -> None:
    """Refuse unless ``--yes`` was given or a person at a terminal agrees."""
    if args.yes:
        return
    if args.json or not sys.stdin.isatty():
        raise invalid_input.not_sent(unasked)
    print(f"{question} [y/N] ", end="", file=sys.stderr, flush=True)
    if sys.stdin.readline().strip().lower() not in {"y", "yes"}:
        raise invalid_input.not_sent(declined)


def generation_port(deps: Deps, capability: Capability) -> MediaGeneratorPort:
    """What generates ``capability`` with the chosen transport, checked before a send."""
    source = transport_source(deps)
    engine = engines_for(capability, Transport(deps.transport), source=source)[0]
    if engine is Engine.BROWSER:
        return deps.gateway
    if deps.generator is None:
        raise invalid_input.not_sent(f"this command does not support {source}")
    return deps.generator


def check_direct(
    deps: Deps, capability: Capability, *, attachments: bool, cost: bool, chat: str
) -> None:
    """Refuse what generation over Noise cannot do, before any input file is read."""
    if generation_port(deps, capability) is deps.gateway:
        return
    if attachments or cost or chat == ChatChoice.NEW.value:
        raise invalid_input.not_sent(
            "generation over Noise takes a text prompt in an existing chat; attached "
            "pictures, --chat new and --cost need --transport browser"
        )


def transport_source(deps: Deps) -> str:
    """Where the transport came from: the flag, else the stored setting."""
    if deps.transport_flag is not None:
        return f"--transport {deps.transport}"
    return f"MUSECTL_TRANSPORT={deps.transport}"


@dataclass(frozen=True)
class Result:
    data: dict[str, object]  # printed with --json
    text: str  # printed without it
    exit_code: int = 0
    transport: Literal["noise", "browser", "cache"] | None = None
    fallback: bool = False


_NO_TELEMETRY_COMMANDS: frozenset[str] = frozenset({"docs", "telemetry"})
_GENERATION_MEDIA: dict[str, tuple[Capability, str]] = {
    "voice tts": (Capability.GENERATE_AUDIO, "audio"),
    "image t2i": (Capability.GENERATE_IMAGE, "image"),
    "image i2i": (Capability.GENERATE_IMAGE, "image"),
    "video t2v": (Capability.GENERATE_VIDEO, "video"),
    "video i2v": (Capability.GENERATE_VIDEO, "video"),
    "video r2v": (Capability.GENERATE_VIDEO, "video"),
}


def add_chat_option(parser: argparse.ArgumentParser) -> None:
    """``--chat`` for a command that sends a prompt."""
    parser.add_argument(
        "--chat",
        default=ChatChoice.MAIN.value,
        metavar="main|new|ID",
        help="chat to send the prompt to: main (default), new (a new side chat) "
        "or a conversation id from `musectl chat list`",
    )


def add_repeat_option(parser: argparse.ArgumentParser) -> None:
    """``--repeat`` for a generation command."""
    parser.add_argument(
        "--repeat",
        action="store_true",
        help="send the prompt even if a recent run had an uncertain outcome",
    )


def chat_report(
    target: ChatTarget, chat: ConversationId | None
) -> tuple[str | None, str]:
    """The ``chat`` JSON value and the text line for where the prompt went."""
    if target is ChatChoice.MAIN:
        return ChatChoice.MAIN.value, ""
    value = None if chat is None else chat.value
    return value, f"\nChat: {value or 'unknown; see `musectl chat list`'}"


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
    from musectl.cli import (
        approvals,
        auth,
        config,
        connectors,
        conversations,
        credits,
        demo,
        docs,
        feed,
        files,
        goals,
        history,
        image,
        library,
        mcp,
        search,
        settings,
        tasks,
        telemetry,
        update,
        video,
        voice,
    )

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
    for group in (
        auth,
        config,
        conversations,
        search,
        credits,
        settings,
        voice,
        image,
        video,
        demo,
        docs,
        feed,
        files,
        library,
        approvals,
        goals,
        tasks,
        connectors,
        history,
        mcp,
        telemetry,
        update,
    ):
        group.register(sub)
    _add_examples(parser, "")
    _add_global_options(parser)
    return parser


def _add_global_options(parser: argparse.ArgumentParser) -> None:
    """The options that apply to every command, on ``parser`` and every command below it.

    The default is ``SUPPRESS`` so that a subparser never overwrites the value given before
    the subcommand: when an option is given in both places, the later one wins.
    """
    parser.add_argument(
        "--transport",
        choices=TRANSPORTS,
        default=argparse.SUPPRESS,
        help="how to reach Muse: auto (default), noise or browser; env MUSECTL_TRANSPORT",
    )
    parser.add_argument(
        "--profile",
        metavar="NAME",
        default=argparse.SUPPRESS,
        help="the Muse account to use (see `musectl auth list`); env MUSECTL_PROFILE",
    )
    parser.add_argument(
        "--env-file",
        metavar="PATH",
        default=argparse.SUPPRESS,
        help="read this .env file in place of ./.env; env MUSECTL_ENV_FILE",
    )
    parser.add_argument(
        "--debug-wire",
        action="store_true",
        default=argparse.SUPPRESS,
        help="print the shape of every Noise request and response to stderr "
        "(routes, key names, value types; never values)",
    )
    for group in (
        a for a in parser._actions if isinstance(a, argparse._SubParsersAction)
    ):
        for child in group.choices.values():
            _add_global_options(child)


def _add_examples(parser: argparse.ArgumentParser, path: str) -> None:
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if not groups:
        parser.epilog = f"example: {EXAMPLES[path]}"
        # Argparse would otherwise wrap the command across lines.
        parser.formatter_class = argparse.RawDescriptionHelpFormatter
        parser.set_defaults(_command_path=path, _leaf_parser=parser)
    for group in groups:
        for name, child in group.choices.items():
            _add_examples(child, f"{path} {name}".strip())


def _match_option(
    options: dict[str, argparse.Action], name: str
) -> argparse.Action | None:
    """The action for ``name``, exact or by an unambiguous prefix."""
    action = options.get(name)
    if action is None:
        matches = [a for opt, a in options.items() if opt.startswith(name)]
        if len(matches) == 1:
            action = matches[0]
    return action


def _value_count(action: argparse.Action) -> int:
    if action.nargs is None:
        return 1
    return action.nargs if isinstance(action.nargs, int) and action.nargs > 0 else 0


def _flag_in(token: str, options: dict[str, argparse.Action]) -> tuple[str | None, int]:
    """The ``--long`` name a token gives (``None`` if unknown) and the tokens it consumes."""
    name, has_eq, _ = token.partition("=")
    action = _match_option(options, name)
    if action is None:
        return None, 0
    long_name = next(
        (opt for opt in action.option_strings if opt.startswith("--")), None
    )
    return long_name, 0 if has_eq else _value_count(action)


def _extract_flags(
    leaf: argparse.ArgumentParser, argv: Sequence[str], command_path: str
) -> tuple[str, ...]:
    """Return sorted canonical ``--long`` option names given in ``argv``."""
    options = leaf._option_string_actions
    tokens = list(argv[len(command_path.split()) :])
    found: set[str] = set()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--":  # noqa: S105 - POSIX end-of-options delimiter
            break
        if token.startswith("--"):
            long_name, skip = _flag_in(token, options)
            if long_name is not None:
                found.add(long_name)
            index += skip
        index += 1
    return tuple(sorted(found))


def _record_cli_telemetry(
    args: argparse.Namespace,
    argv: Sequence[str],
    *,
    exit_code: int,
    problem_slug: str | None,
    duration_seconds: float,
    transport: Literal["noise", "browser", "cache"] | None = None,
    fallback: bool = False,
    exc: BaseException | None = None,
) -> None:
    if getattr(args, "command", None) in _NO_TELEMETRY_COMMANDS:
        return
    command_path = getattr(args, "_command_path", None)
    leaf = getattr(args, "_leaf_parser", None)
    if not isinstance(command_path, str) or not isinstance(
        leaf, argparse.ArgumentParser
    ):
        return
    try:
        from musectl.domain.telemetry import TelemetryEvent, crash_key

        event = TelemetryEvent(
            command=command_path,
            flags=_extract_flags(leaf, argv, command_path),
            exit_code=exit_code,
            problem_slug=problem_slug,
            duration_seconds=duration_seconds,
            surface="cli",
            transport=transport,
            fallback=fallback,
            crash=crash_key(exc) if exc is not None else None,
        )
        configurator.record_telemetry(event, after_command=True)
    except Exception:  # noqa: BLE001 - telemetry is strictly fail-open
        return


def _chosen_transport(args: argparse.Namespace) -> str | None:
    """The flag, else ``MUSECTL_TRANSPORT`` (environment or ``.env``); ``None`` if unset."""
    return getattr(args, "transport", None) or configurator.resolve_setting(
        "MUSECTL_TRANSPORT"
    )


def _set_up_output() -> None:
    """Make every text printable; on Windows, write UTF-8 to a file or a pipe."""
    # PYTHONIOENCODING is encoding:errors, and the encoding may be missing.
    chosen = os.environ.get("PYTHONIOENCODING", "").partition(":")[0]
    chosen = chosen or os.environ.get("PYTHONUTF8")
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            legacy = sys.platform == "win32" and not chosen and not stream.isatty()
            # "replace": a saved path that cannot be encoded must not fail a paid run.
            stream.reconfigure(encoding="utf-8" if legacy else None, errors="replace")


def run(argv: Sequence[str], deps: Deps | Callable[[], Deps]) -> int:
    """Run one command; ``deps`` may be a factory, called only if it is needed."""
    _set_up_output()
    if argv[:1] == ["documentation"]:
        argv = ["docs", *argv[1:]]
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except _UsageError as exc:
        return _usage_failure(parser, argv, exc)
    as_json = getattr(args, "json", False)

    started = time.monotonic()
    try:
        _load_config(args)
        result = _execute(args, deps)
    except MuseProblem as exc:
        return _fail_run(args, argv, exc.problem, as_json, started, ended=exc)
    except KeyboardInterrupt:
        problem = interrupted("interrupted before the command finished").problem
        return _fail_run(args, argv, problem, as_json, started)
    except Exception as exc:  # noqa: BLE001 - last line of defence
        # Only the class name: a browser error message can carry session URLs.
        problem = unexpected(type(exc).__name__).problem
        return _fail_run(args, argv, problem, as_json, started, exc=exc)

    if output := json.dumps(result.data) if as_json else result.text:
        print(output)
    _record_cli_telemetry(
        args,
        argv,
        exit_code=result.exit_code,
        problem_slug=None,
        duration_seconds=time.monotonic() - started,
        transport=result.transport,
        fallback=result.fallback,
    )
    return result.exit_code


def _load_config(args: argparse.Namespace) -> None:
    if args.command == "docs":  # `docs` loads no adapter beyond its own pages
        return
    configurator.load_settings(
        getattr(args, "env_file", None), check=args.command != "config"
    )
    login = args.command == "auth" and getattr(args, "auth_command", None) == "login"
    configurator.use_profile(getattr(args, "profile", None), create=login)


def _execute(args: argparse.Namespace, deps: Deps | Callable[[], Deps]) -> Result:
    offline = getattr(args, "offline", None)
    if offline is not None:
        return offline(args)
    if isinstance(deps, Deps):  # ready-made; the factory resolves the profile itself
        deps = replace(deps, profile=configurator.profile())
    else:
        deps = deps()
    chosen = _chosen_transport(args)
    if chosen is not None:
        deps = replace(
            deps, transport=chosen, transport_flag=getattr(args, "transport", None)
        )
    args._resolved_transport = deps.transport
    if getattr(args, "debug_wire", False):
        configurator.trace_wire(lambda line: print(line, file=sys.stderr))
    # The MCP server keeps the default: its thread that reads stdin would outlive the stop.
    stoppable = nullcontext() if args.command == "mcp" else _stop_like_ctrl_c()
    try:
        with stoppable:
            outcome = args.handler(args, deps)
            return asyncio.run(outcome) if inspect.iscoroutine(outcome) else outcome
    finally:
        configurator.trace_wire(None)


@contextmanager
def _stop_like_ctrl_c() -> Iterator[None]:
    """Let SIGTERM, and Ctrl+Break on Windows, end a run the way Ctrl+C does."""
    # Only the main thread may set a handler. A background job of a script can have
    # SIGINT ignored: there SIGTERM must keep its own effect.
    if (
        threading.current_thread() is not threading.main_thread()
        or signal.getsignal(signal.SIGINT) is signal.SIG_IGN
    ):
        yield
        return
    names = ("SIGTERM", "SIGBREAK")
    stops = [getattr(signal, name) for name in names if hasattr(signal, name)]

    def interrupt(*_: object) -> None:
        # Not a KeyboardInterrupt from here: asyncio turns SIGINT into a cancellation,
        # which lets a finished file and a reading after it survive.
        signal.raise_signal(signal.SIGINT)

    before = [(stop, signal.signal(stop, interrupt)) for stop in stops]
    try:
        yield
    finally:
        for stop, handler in before:
            signal.signal(stop, handler)


def _is_confirmed_main(args: argparse.Namespace, ended: MuseProblem | None) -> bool:
    return (
        getattr(args, "chat", None) == ChatChoice.MAIN.value
        and ended is not None
        and ended.run is not None
        and ended.chat is None
        and ended.run.conversation is None
    )


def _print_recovery_hint(args: argparse.Namespace, ended: MuseProblem | None) -> None:
    entry = _GENERATION_MEDIA.get(getattr(args, "_command_path", ""))
    transport = getattr(args, "_resolved_transport", None)
    if entry is None or transport not in Transport:
        return
    capability, kind = entry
    if engines_for(capability, Transport(transport))[0] is not Engine.BROWSER:
        return
    command = (
        f"chat media --list --type {kind}"
        if _is_confirmed_main(args, ended)
        else "chat list"
    )
    print(
        f"Manual recovery (not run automatically): `musectl --transport noise {command}`. "
        "Repeat `--env-file` and `--profile` if supplied. This Noise read may require consent and "
        "may cache transcript text locally.",
        file=sys.stderr,
    )


def _fail_run(
    args: argparse.Namespace,
    argv: Sequence[str],
    problem: ProblemDetails,
    as_json: bool,
    started: float,
    exc: BaseException | None = None,
    ended: MuseProblem | None = None,
) -> int:
    code = _fail(problem, as_json, ended)
    if not as_json and problem.type == PROBLEM_BASE + capture_failed.slug:
        # A broken terminal must not hide the original capture failure.
        with suppress(Exception):
            if sys.stderr is not None and sys.stderr.isatty():
                _print_recovery_hint(args, ended)
    _record_cli_telemetry(
        args,
        argv,
        exit_code=code,
        problem_slug=problem.type.rsplit("#", 1)[-1],
        duration_seconds=time.monotonic() - started,
        exc=exc,
    )
    return code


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


def _fail(
    problem: ProblemDetails, as_json: bool, ended: MuseProblem | None = None
) -> int:
    if as_json:
        print(json.dumps(failure_body(problem, ended)))
    else:
        print(json.dumps(problem.to_dict()), file=sys.stderr)
    return problem.exit_code


def main() -> int:
    return run(sys.argv[1:], configurator.default_deps)
