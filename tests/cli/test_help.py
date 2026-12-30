import argparse
import shlex
import subprocess
import sys
from collections.abc import Iterator
from importlib.metadata import version

import pytest

from musectl.cli import build_parser

LEAVES = {
    "auth login",
    "auth status",
    "auth logout",
    "auth list",
    "auth use",
    "chat list",
    "chat media",
    "chat show",
    "chat sync",
    "chat send",
    "chat delete",
    "search",
    "credits",
    "settings show",
    "settings set",
    "voice tts",
    "voice list",
    "voice custom create",
    "voice custom list",
    "voice custom delete",
    "voice timings-model",
    "image t2i",
    "image i2i",
    "video t2v",
    "video i2v",
    "video r2v",
    "demo",
    "docs",
    "history list",
    "history show",
    "history clear",
    "feed sync",
    "feed show",
    "library list",
    "library get",
    "files ls",
    "files get",
    "approvals list",
    "goals list",
    "goals show",
    "tasks list",
    "tasks runs",
    "tasks pause",
    "tasks resume",
    "connectors list",
    "connectors show",
    "mcp run",
    "mcp setup",
    "telemetry status",
    "telemetry show",
    "telemetry on",
    "telemetry off",
    "update",
    "config set",
    "config get",
    "config unset",
    "config list",
    "config path",
}


def walk(
    parser: argparse.ArgumentParser, path: str = ""
) -> Iterator[tuple[str, argparse.ArgumentParser]]:
    yield path, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from walk(child, f"{path} {name}".strip())


def leaves() -> dict[str, argparse.ArgumentParser]:
    return {
        path: parser
        for path, parser in walk(build_parser())
        if not any(isinstance(a, argparse._SubParsersAction) for a in parser._actions)
    }


def test_version(capsys):
    parser = build_parser()
    with pytest.raises(SystemExit) as exc:
        parser.parse_args(["--version"])

    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"musectl {version('musectl')}"


def test_every_command_and_argument_has_help():
    missing = []
    for path, parser in walk(build_parser()):
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                described = {c.dest for c in action._choices_actions if c.help}
                missing += [f"{path} {n}" for n in set(action.choices) - described]
            elif not action.help:
                missing.append(f"{path} {action.dest}")

    assert missing == []


def test_every_leaf_shows_an_example_that_parses():
    found = leaves()
    assert set(found) == LEAVES
    for path, parser in found.items():
        assert parser.epilog, path
        line = parser.epilog.removeprefix("example: ")
        assert line in parser.format_help(), path  # not re-wrapped
        program, *argv = shlex.split(line)
        assert program == "musectl"
        assert " ".join(argv).startswith(path)
        build_parser().parse_args(argv)


@pytest.mark.parametrize(
    "argv", [None, ["docs"], ["docs", "--search", "problem"]], ids=str
)
def test_parsing_and_docs_load_no_browser_or_session_adapter(argv):
    action = (
        "cli.build_parser()"
        if argv is None
        else f"sys.argv = ['musectl', *{argv!r}]; assert cli.main() == 0"
    )
    code = (
        f"import sys; from musectl import cli; {action}; "
        "print([m for m in sys.modules if m.startswith(('musectl.adapters.', "
        "'playwright'))], file=sys.stderr)"
    )

    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )

    assert done.returncode == 0, done.stderr
    allowed = [] if argv is None else ["musectl.adapters.docs_pages"]
    assert done.stderr.strip() == str(allowed)
