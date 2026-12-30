"""Command examples, and what to tell a user whose command line was wrong."""

from __future__ import annotations

import argparse
import contextlib
import difflib
import io
import re
import shlex
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import PurePath

TRANSPORTS = ("auto", "noise", "browser")
EXAMPLES = {
    "auth login": "musectl auth login",
    "auth status": "musectl auth status --json",
    "auth logout": "musectl auth logout --yes",
    "auth list": "musectl auth list --json",
    "auth use": "musectl auth use work",
    "chat list": "musectl chat list --limit 10 --json",
    "chat media": "musectl chat media --list --type image --json",
    "chat show": "musectl chat show --limit 10",
    "chat sync": "musectl chat sync --from-beginning",
    "chat delete": "musectl chat delete CHAT_ID",
    "chat send": 'musectl chat send "What does Auto voice mean?"',
    "search": 'musectl search "red fox" --chat main --limit 5',
    "credits": "musectl credits --json",
    "settings show": "musectl settings show --json",
    "settings set": "musectl settings set theme Blue",
    "voice tts": 'musectl voice tts "Hello there." --voice Helio --out-file hi.mp3',
    "voice list": "musectl voice list --gender F --accent UK",
    "voice custom create": 'musectl voice custom create Marcus --voice Helio --speed 70 --style "deep, calm"',
    "voice custom list": "musectl voice custom list",
    "voice custom delete": "musectl voice custom delete Marcus",
    "voice timings-model": "musectl voice timings-model",
    "image t2i": 'musectl image t2i "a red fox in snow" --aspect 16:9 --out art',
    "image i2i": 'musectl image i2i "make it night" --ref photo.png',
    "video t2v": 'musectl video t2v "waves at sunset" --aspect 9:16',
    "video i2v": 'musectl video i2v photo.png "the camera moves closer"',
    "video r2v": 'musectl video r2v "the fox runs" --ref fox.png',
    "demo": "musectl demo image --out-dir samples",
    "docs": "musectl docs --search aspect",
    "history list": "musectl history list",
    "history show": "musectl history show 12 --json",
    "history clear": "musectl history clear --yes",
    "feed sync": "musectl feed sync --timezone UTC",
    "feed show": "musectl feed show --limit 20",
    "library list": "musectl library list --view images --limit 20 --json",
    "library get": "musectl library get workspace/imagine_media/image.webp --view images --json",
    "files ls": "musectl files ls workspace --json",
    "files get": "musectl files get workspace/note.txt --json",
    "approvals list": "musectl approvals list --json",
    "goals list": "musectl goals list --json",
    "goals show": "musectl goals show GOAL_ID",
    "tasks list": "musectl tasks list --json",
    "tasks runs": "musectl tasks runs --task TASK_ID --limit 5",
    "tasks pause": "musectl tasks pause TASK_ID",
    "tasks resume": "musectl tasks resume TASK_ID --yes --json",
    "connectors list": "musectl connectors list --connected",
    "connectors show": "musectl connectors show CONNECTOR_ID --json",
    "mcp run": "musectl mcp run --no-spend",
    "mcp setup": "musectl mcp setup --target claude-desktop",
    "update": "musectl update",
    "telemetry status": "musectl telemetry status --json",
    "telemetry show": "musectl telemetry show --weeks 4",
    "telemetry on": "musectl telemetry on",
    "telemetry off": "musectl telemetry off",
    "config set": "musectl config set MUSECTL_TRANSPORT noise",
    "config get": "musectl config get MUSECTL_TRANSPORT --show-origin",
    "config unset": "musectl config unset MUSECTL_TRANSPORT",
    "config list": "musectl config list --show-origin --all",
    "config path": "musectl config path",
}

# Options people expect from other tools, and why there is none.
_ABSENT = {
    "--duration": "Muse has no duration flag; write the length in the prompt",
    "--model": "Muse offers no model control here",
    "--count": "Muse offers no count control here",
}
# The image and video commands name the output directory differently.
_ALIASES = {"--out": "--out-dir", "--out-dir": "--out"}
# A value with one of these names a file, so it must not become a directory.
_FILE_SUFFIXES = {
    *(".aac", ".flac", ".m4a", ".mp3", ".ogg", ".wav"),
    *(".avif", ".bmp", ".gif", ".jpeg", ".jpg", ".png", ".webp"),
    *(".mkv", ".mov", ".mp4", ".webm"),
}
_WRITES = {"voice": ".mp3", "image": ".webp", "video": ".mp4"}
I2V_ASPECT_REFUSAL = "the clip takes the source picture's shape"
_REPAIR = {
    "chat media": "Use `musectl chat media --list --since 2026-01-01T00:00:00+00:00`.",
    "library list": "Use `musectl library list --view images --json`.",
    "library get": "Use `musectl library get ID --view images`.",
    "files ls": "Use `musectl files ls [PATH]`.",
    "files get": "Use `musectl files get PATH`.",
}


def command_line(argv: Sequence[str]) -> str:
    """``musectl`` plus ``argv``, quoted for this platform's shell."""
    return " ".join(["musectl", *map(_quote, argv)])


def _quote(value: str) -> str:
    if sys.platform != "win32":
        return shlex.quote(value)
    if re.fullmatch(r"[\w./:\\=-]+", value):
        return value
    # shortcut: cmd.exe still expands %VAR% and ignores single quotes; PowerShell
    # is the Windows default. Detect the shell if cmd users report it.
    # PowerShell also reads typographic quotes as quotes.
    if not set('"$`\u201c\u201d\u201e') & set(value):
        # A trailing backslash would otherwise escape the closing quote.
        trailing = len(value) - len(value.rstrip("\\"))
        return f'"{value}' + "\\" * trailing + '"'
    return "'" + re.sub("(['\u2018-\u201b])", r"\1\1", value) + "'"


def advise(parser: argparse.ArgumentParser, argv: Sequence[str]) -> str | None:
    """What to say about the rejected ``argv``; a command only if it parses."""
    candidate, reached, path, notes = _repair(parser, argv)
    failure = _failure(parser, candidate)
    group = _group(reached)
    if failure is None and candidate != list(argv):
        notes.append(f"Did you mean: {command_line(candidate)}")
    elif group is not None and path:
        names = ", ".join(group.choices)
        notes.append(f"`musectl {path}` needs a subcommand: {names}.")
    elif group is not None:
        notes.append("Run `musectl --help`, or read the manual with `musectl docs`.")
    elif failure and "required" in failure:
        notes.append(f"Example: {EXAMPLES[path]}")
    return "\n".join(notes) or None


def _failure(parser: argparse.ArgumentParser, argv: list[str]) -> str | None:
    """Why ``argv`` is rejected, or None if it parses."""
    try:
        # --help and --version print and exit: they parse, silently here.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(SystemExit):
            parser.parse_args(argv)
    except Exception as exc:  # noqa: BLE001 - the caller's parser error class
        return str(exc)
    return None


def _group(
    parser: argparse.ArgumentParser,
) -> argparse._SubParsersAction[argparse.ArgumentParser] | None:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def _command(parser: argparse.ArgumentParser, word: str) -> list[str]:
    """The subcommand names ``word`` stands for below ``parser``; [] if unknown."""
    group = _group(parser)
    assert group is not None  # noqa: S101
    if word in group.choices:
        return [word]
    nested = [
        [name, word]
        for name, child in group.choices.items()
        if (below := _group(child)) is not None and word in below.choices
    ]
    if len(nested) == 1:
        return nested[0]
    return difflib.get_close_matches(word, list(group.choices), 1)


def _names(
    root: argparse.ArgumentParser,
    parser: argparse.ArgumentParser,
    word: str,
    path: list[str],
) -> tuple[argparse.ArgumentParser, list[str], bool]:
    """Where ``word`` leads from ``parser``; True if it belongs in another group."""
    group = _group(parser)
    assert group is not None  # noqa: S101
    if path and word not in group.choices:
        elsewhere = _command(root, word)
        if len(elsewhere) == 2:  # the right word under the wrong group
            return root, elsewhere, True
    return parser, _command(parser, word), False


def _repair(
    parser: argparse.ArgumentParser, argv: Sequence[str]
) -> tuple[list[str], argparse.ArgumentParser, str, list[str]]:
    """``argv`` with the recognisable mistakes mended, and where that led."""
    rest = list(argv)
    fixed: list[str] = []
    path: list[str] = []
    moved: list[str] = []
    parser = _walk(parser, rest, fixed, path, moved)
    notes: list[str] = []
    if _group(parser) is None:
        fixed += _repair_options(parser, rest, " ".join(path), notes)
        if " ".join(path) in _REPAIR and not notes:
            notes.append(_REPAIR[" ".join(path)])
    else:
        fixed += rest
    end = fixed.index("--") if "--" in fixed else len(fixed)
    fixed[end:end] = moved
    return fixed, parser, " ".join(path), notes


def _walk(
    root: argparse.ArgumentParser,
    rest: list[str],
    fixed: list[str],
    path: list[str],
    moved: list[str],
) -> argparse.ArgumentParser:
    """Follow the command words of ``rest`` from ``root``, mending them on the way.

    Consumes ``rest`` up to the command reached, which it returns; the mended
    words go to ``fixed`` and ``path``, and ``--json`` to ``moved``.
    """
    parser = root
    while rest and _group(parser) is not None:
        word = rest[0]
        if word == "--json":  # belongs after the command
            moved.append(rest.pop(0))
            continue
        if word == "--transport" or word.startswith("--transport="):
            fixed += _repair_transport(rest)
            continue
        if word.startswith("-"):
            fixed.append(rest.pop(0))
            continue
        parser, names, misplaced = _names(root, parser, word, path)
        if misplaced:
            fixed.remove(path.pop())
        if not names:
            break
        rest.pop(0)
        parser = _descend(parser, names)
        fixed += names
        path += names
    return parser


def _descend(
    parser: argparse.ArgumentParser, names: list[str]
) -> argparse.ArgumentParser:
    """The subcommand parser that ``names`` lead to from ``parser``."""
    for name in names:
        group = _group(parser)
        assert group is not None  # noqa: S101
        parser = group.choices[name]
    return parser


def _repair_transport(rest: list[str]) -> list[str]:
    """The global ``--transport`` option and its value, the value mended."""
    name, equals, value = rest.pop(0).partition("=")
    if equals:
        return [f"{name}={_closest(value, TRANSPORTS)}"]
    return [name, _closest(rest.pop(0), TRANSPORTS)] if rest else [name]


def _repair_options(
    leaf: argparse.ArgumentParser, rest: list[str], path: str, notes: list[str]
) -> list[str]:
    fixed: list[str] = []
    while rest:
        token = rest.pop(0)
        if token == "--":  # noqa: S105 - a command-line word
            return [*fixed, token, *rest]
        name = token.partition("=")[0]
        if not name.startswith("--") or " " in name:
            fixed.append(token)
            continue
        fixed += _repair_option(leaf, token, rest, path, notes)
    return fixed


def _repair_option(
    leaf: argparse.ArgumentParser,
    token: str,
    rest: list[str],
    path: str,
    notes: list[str],
) -> list[str]:
    """One long option mended; takes its value from ``rest`` when it needs it."""
    name, equals, value = token.partition("=")
    target = value if equals else next(iter(rest), "")
    if name in ("--out", "--out-dir"):
        mended = _repair_out(token, rest, path, target)
        if mended is not None:
            return mended
    options = leaf._option_string_actions
    # Argparse accepts an unambiguous abbreviation, so leave one as typed.
    known = [name] if name in options else [o for o in options if o.startswith(name)]
    if len(known) == 1:
        return _with_choice(name, equals, value, rest, options[known[0]].choices)
    reason = _why_absent(name, path)
    if reason:
        notes.append(f"There is no {name} option for {path}: {reason}.")
        if not equals:
            _drop_value(rest)
        return []
    known = _stand_in(options, name, target, path)
    if not known:
        return [token]
    return _with_choice(known[0], equals, value, rest, options[known[0]].choices)


def _repair_out(
    token: str, rest: list[str], path: str, target: str
) -> list[str] | None:
    """``--out`` or ``--out-dir`` sent where its value says it belongs, or None."""
    name, equals, value = token.partition("=")
    suffix = PurePath(target).suffix.lower()
    if suffix in _FILE_SUFFIXES:
        if suffix != _WRITES.get(path.partition(" ")[0]):
            return [token] if equals or not rest else [token, rest.pop(0)]
        return [f"--out-file={value}"] if equals else ["--out-file", rest.pop(0)]
    if name != "--out":
        return None
    if equals:
        return [f"--out-dir={value}" if value else "--out-dir"]
    return ["--out-dir", *([rest.pop(0)] if rest else [])]


def _with_choice(
    name: str,
    equals: str,
    value: str,
    rest: list[str],
    choices: Iterable[object] | None,
) -> list[str]:
    """Option ``name`` with its value, mended to the nearest of ``choices``."""
    if choices is None:
        return [name + equals + value]
    if equals:
        return [f"{name}={_closest(value, choices)}"]
    return [name, _closest(rest.pop(0), choices)] if rest else [name]


def _drop_value(rest: list[str]) -> None:
    """Remove the value that went with an option the command does not have."""
    if rest and not rest[0].startswith("-"):
        rest.pop(0)


def _why_absent(name: str, path: str) -> str | None:
    """Why ``path`` has no option ``name``, for the ones people expect."""
    if path == "video i2v" and name == "--aspect":
        return I2V_ASPECT_REFUSAL
    return _ABSENT.get(name)


def _closest(value: str, choices: Iterable[object]) -> str:
    """``value``, or the choice it is a typo of."""
    allowed = [str(choice) for choice in choices]
    if any(":" in choice for choice in allowed):
        # A ratio that is spelled nearly alike is a different shape.
        spelled = re.sub("[x/.-]", ":", value.lower())
        return spelled if spelled in allowed else value
    close = difflib.get_close_matches(value, allowed, 1)
    return value if value in allowed or not close else close[0]


def _stand_in(
    options: Mapping[str, argparse.Action], name: str, target: str, path: str
) -> list[str]:
    """The option meant by the unknown ``name`` whose value is ``target``."""
    spelled = "--out-dir" if name == "--outdir" else name
    alias = spelled if spelled in options else _ALIASES.get(spelled)
    long = [o for o in options if o.startswith("--")]
    # Swapped letters first; then compared without "--", which would make
    # unrelated names look close.
    known = (
        [alias]
        if alias is not None and alias in options
        else [o for o in long if sorted(o) == sorted(name)]
        or [
            f"--{close}"
            for close in difflib.get_close_matches(
                name[2:], [o[2:] for o in long], 1, cutoff=0.75
            )
        ]
    )
    suffix = PurePath(target).suffix.lower()
    writes = _WRITES.get(path.partition(" ")[0])
    meant = known[0] if known else None
    if meant in ("--out", "--out-dir") and suffix in _FILE_SUFFIXES:
        return ["--out-file"] if suffix == writes else []
    if meant == "--out-file" and suffix not in ("", writes):
        return []
    return known
