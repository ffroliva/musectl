"""Keeps the documentation true: links, problem types, commands, version, examples."""

from __future__ import annotations

import argparse
import re
import runpy
import shlex
import subprocess
import sys
import tomllib
import types
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

from musectl.domain.problem import ALL_KINDS

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
# Fences in these languages hold commands; "text" holds trees and output.
SHELL_FENCES = ("", "sh", "bash", "shell", "console", "powershell")
_FENCE = re.compile(r"^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```", re.MULTILINE | re.DOTALL)
_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_relative_links_resolve() -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.md"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
        encoding="utf-8",
    ).stdout
    files = [ROOT / name for name in listed.split("\0") if name]
    files = [f for f in files if f.parent == ROOT or f.is_relative_to(DOCS)]
    assert files
    broken = []
    for source in files:
        prose = _FENCE.sub("", _read(source))
        for target in _LINK.findall(re.sub(r"`[^`\n]*`", "", prose)):
            if re.match(r"[a-z][a-z0-9+.-]*:|#", target, re.IGNORECASE):
                continue
            if not (source.parent / unquote(target.split("#")[0])).exists():
                broken.append(f"{source.relative_to(ROOT)}: {target}")
    assert not broken


def test_every_problem_kind_is_documented_with_its_exit_code() -> None:
    parts = re.split(
        r"^## (\S+)[ \t]*$", _read(DOCS / "problems.md"), flags=re.MULTILINE
    )
    sections = dict(zip(parts[1::2], parts[2::2], strict=False))
    for kind in ALL_KINDS:
        assert kind.slug in sections, f"no heading for {kind.slug}"
        found = re.search(r"\*\*Exit:\*\* (\d+)", sections[kind.slug])
        assert found, kind.slug
        assert int(found[1]) == kind.exit_code, kind.slug


def _parser() -> argparse.ArgumentParser:
    # Imported here so that the other tests do not depend on it.
    from musectl.cli import build_parser

    return build_parser()


def _walk(
    parser: argparse.ArgumentParser, path: str
) -> Iterator[tuple[str, argparse.ArgumentParser]]:
    yield path, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from _walk(child, f"{path} {name}")


def test_usage_names_every_command_and_option() -> None:
    usage = _read(DOCS / "USAGE.md")
    missing = []
    for path, parser in _walk(_parser(), "musectl"):
        names = [path]
        for action in parser._actions:
            names += [o for o in action.option_strings if o.startswith("--")]
        for name in names:
            if not re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", usage):
                missing.append(f"{path}: {name}")
    assert not missing


def test_the_wheel_ships_the_pages_and_the_voice_list(monkeypatch) -> None:
    # hatchling is a build requirement only, so its hook interface is stood in for.
    names = ["hatchling", "builders", "hooks", "plugin", "interface"]
    for end in range(1, len(names) + 1):
        name = ".".join(names[:end])
        module = types.ModuleType(name)
        module.__dict__["BuildHookInterface"] = object
        monkeypatch.setitem(sys.modules, name, module)
    hook = runpy.run_path(str(ROOT / "hatch_build.py"))["DocsBuildHook"]()
    hook.root = str(ROOT)
    build_data: dict = {"force_include": {}}

    hook.initialize("standard", build_data)

    shipped = set(build_data["force_include"].values())
    assert "musectl/_docs/USAGE.md" in shipped
    assert "musectl/_docs/reference/voice-list.md" in shipped


def test_the_commands_are_musectl_and_its_short_alias() -> None:
    project = tomllib.loads(_read(ROOT / "pyproject.toml"))["project"]
    assert project["scripts"] == dict.fromkeys(("musectl", "mctl"), "musectl.cli:main")


def test_changelog_top_release_is_the_package_version() -> None:
    project = tomllib.loads(_read(ROOT / "pyproject.toml"))["project"]
    released = re.search(
        r"^## \[?v?(\d+\.\d+\.\d+(?:rc\d+)?)",
        _read(ROOT / "CHANGELOG.md"),
        re.MULTILINE,
    )
    assert released
    assert released[1] == project["version"]


def _command_lines(path: Path) -> Iterator[list[str]]:
    for language, body in _FENCE.findall(_read(path)):
        if language.strip().lower() not in SHELL_FENCES:
            continue
        for line in re.sub(r"[\\`]\r?\n", " ", body).splitlines():
            line = re.sub(r"^\s*(\$ |PS> )?(uv run )?", "", line)
            if not re.match(r"(musectl|mctl)(\s|$)", line):
                continue
            words = shlex.split(line, comments=True)[1:]
            for end, word in enumerate(words):
                if word in {"|", "||", "&&", ";", ">", "2>"}:
                    words = words[:end]
                    break
            yield words


def test_documented_command_lines_parse() -> None:
    parser = _parser()
    bad = []
    count = 0
    for path in [ROOT / "README.md", *sorted(DOCS.glob("*.md"))]:
        for words in _command_lines(path):
            count += 1
            try:
                parser.parse_args(words)
            except SystemExit as exc:  # --help and --version exit 0
                if exc.code:
                    bad.append(f"{path.name}: {shlex.join(words)}")
            except Exception as exc:  # noqa: BLE001 - the parser's usage error
                bad.append(f"{path.name}: {shlex.join(words)}: {exc}")
    assert count
    assert not bad, bad


def test_pages_are_ascii_so_a_windows_pipe_can_print_them() -> None:
    pages = [*DOCS.glob("*.md"), *DOCS.glob("reference/*.md")]
    bad = [p.name for p in pages if not p.read_text("utf-8").isascii()]
    assert not bad, bad


def test_every_browser_install_command_names_the_pinned_playwright() -> None:
    pinned = re.search(r'"playwright==([\d.]+)"', _read(ROOT / "pyproject.toml"))
    assert pinned
    problem = ROOT / "src/musectl/domain/problem.py"
    files = [ROOT / "README.md", ROOT / "llms.txt", problem, *DOCS.glob("*.md")]
    named = re.compile(r"playwright==(\d+\.\d+\.\d+)")
    found = {v for file in files for v in named.findall(_read(file))}
    assert found == {pinned[1]}
    ranged = [f.name for f in DOCS.glob("*.md") if ">=1.65" in _read(f)]
    assert not ranged, ranged


def test_the_source_archive_keeps_every_page_the_wheel_ships() -> None:
    project = tomllib.loads(_read(ROOT / "pyproject.toml"))
    sdist = project["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert not {"/docs", "/docs/reference"} & set(sdist["exclude"])


def test_authentication_exit_3_causes_include_a_slow_page() -> None:
    section = _read(DOCS / "AUTHENTICATION.md").split("\n## Session expiry\n")[1]
    section = section.split("\n## ")[0].lower()
    assert "exit 3" in section
    assert "slow" in section
