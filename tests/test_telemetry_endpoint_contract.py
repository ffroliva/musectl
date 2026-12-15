"""Every key musectl can count is one the telemetry endpoint accepts.

The patterns below copy the allowlist in the endpoint's ``src/index.ts``
(``COMMAND``, ``FLAG``, ``EXIT``, ``VALID_DURATIONS``, ``VALID_SURFACES``,
``VALID_TRANSPORTS``). A report with a key outside them is refused whole, so a new
command, flag, problem slug or bucket that breaks them must change both sides.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path
from typing import get_args

from mcp import Client

from musectl.cli import Deps, build_parser
from musectl.domain.problem import ALL_KINDS
from musectl.domain.telemetry import VALID_TRANSPORTS, DurationBucket, Surface
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

# Copies of the endpoint's src/index.ts allowlist.
COMMAND = re.compile(r"[a-z][a-z0-9_-]*( [a-z][a-z0-9_-]*)*")
COMMAND_MAX = 40
FLAG = re.compile(r"--[a-z][a-z0-9-]{0,30}")
EXIT = re.compile(r"\d{1,3}:[a-z][a-z0-9-]{0,40}")
ENDPOINT_DURATIONS = {"<10s", "<1m", "<5m", "5m+"}
ENDPOINT_SURFACES = {"cli", "mcp"}
ENDPOINT_TRANSPORTS = {"noise", "browser", "cache"}


def _walk(
    parser: argparse.ArgumentParser, path: str = ""
) -> Iterator[tuple[str, argparse.ArgumentParser]]:
    yield path, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from _walk(child, f"{path} {name}".strip())


def test_every_command_path_and_long_flag_is_accepted() -> None:
    commands: set[str] = set()
    flags: set[str] = set()
    for path, parser in _walk(build_parser()):
        if path:
            commands.add(path)
        for action in parser._actions:
            flags.update(o for o in action.option_strings if o.startswith("--"))

    assert commands
    assert flags
    bad_commands = [
        c for c in commands if len(c) > COMMAND_MAX or not COMMAND.fullmatch(c)
    ]
    assert bad_commands == []
    assert [f for f in flags if not FLAG.fullmatch(f)] == []


def test_every_mcp_tool_name_is_accepted(tmp_path: Path) -> None:
    server = build_server(
        McpSettings(tmp_path, False),
        Deps(FakeGateway(), nullcontext, MemoryHistory()),
    )

    async def listed() -> set[str]:
        async with Client(server) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    names = asyncio.run(listed())
    assert names
    assert [n for n in names if len(n) > COMMAND_MAX or not COMMAND.fullmatch(n)] == []


def test_every_exit_key_is_accepted() -> None:
    keys = {"0:ok"} | {f"{kind.exit_code}:{kind.slug}" for kind in ALL_KINDS}
    assert [k for k in keys if not EXIT.fullmatch(k)] == []


def test_closed_sets_match_the_endpoint() -> None:
    assert set(get_args(DurationBucket)) == ENDPOINT_DURATIONS
    assert set(get_args(Surface)) == ENDPOINT_SURFACES
    assert set(VALID_TRANSPORTS) == ENDPOINT_TRANSPORTS
