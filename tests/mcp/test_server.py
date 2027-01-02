"""The stdio transport and ``musectl mcp run``, in a child process.

A real MCP client reads JSON-RPC from the child's stdout, so only a child
process shows whether a stray ``print`` can corrupt the stream.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from musectl.cli import Deps, build_parser, run
from musectl.mcp.server import McpSettings, build_server
from musectl.mcp.spend_tools import SPEND_TOOLS

_INITIALIZE = [
    {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "musectl-tests", "version": "0"},
        },
    },
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
]

_SHOUTING_SERVER = """
import asyncio, sys
from contextlib import nullcontext
from pathlib import Path
from musectl.cli import Deps
from musectl.mcp.server import McpSettings, build_server, serve_stdio
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

server = build_server(McpSettings(Path(sys.argv[1]), no_spend=False), Deps(FakeGateway(), nullcontext, MemoryHistory()))

@server.tool(name="shout")
def shout() -> dict[str, str]:
    print("stray-line")
    return {"status": "ok"}

asyncio.run(serve_stdio(server))
"""

_CLI = "import sys; from musectl.cli import main; sys.exit(main())"


def _converse(
    argv: list[str], requests: list[dict[str, Any]], tmp_path: Path
) -> tuple[dict[int, dict[str, Any]], str, int]:
    """Send ``requests``, wait for every reply, close stdin; replies by id."""
    env = {
        **os.environ,
        "MUSECTL_HOME": str(tmp_path / "home"),
        "PYTHONPATH": str(Path(__file__).parents[2]),  # for ``tests.conftest``
    }
    child = subprocess.Popen(
        [sys.executable, *argv],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd=tmp_path,
        env=env,
    )
    assert child.stdin
    assert child.stdout
    assert child.stderr
    lines: list[str] = []
    errors: list[str] = []
    readers = [
        threading.Thread(target=lambda: lines.extend(child.stdout), daemon=True),  # type: ignore[arg-type]
        threading.Thread(target=lambda: errors.extend(child.stderr), daemon=True),  # type: ignore[arg-type]
    ]
    for reader in readers:
        reader.start()
    wanted = {r["id"] for r in requests if "id" in r}
    try:
        child.stdin.write("".join(json.dumps(r) + "\n" for r in requests))
        child.stdin.flush()
        deadline = time.monotonic() + 30
        replies: dict[int, dict[str, Any]] = {}
        while time.monotonic() < deadline and not wanted <= replies.keys():
            # Every line on stdout must be JSON-RPC; anything else corrupts the stream.
            replies = {m["id"]: m for m in map(json.loads, list(lines)) if "id" in m}
            time.sleep(0.05)
        child.stdin.close()
        code = child.wait(timeout=30)
    finally:
        if child.poll() is None:
            child.kill()
    for reader in readers:
        reader.join(timeout=5)
    replies = {m["id"]: m for m in map(json.loads, lines) if "id" in m}
    assert wanted <= replies.keys(), "".join(errors)
    return replies, "".join(errors), code


def test_stdout_redirected_at_boot(tmp_path: Path) -> None:
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "shout", "arguments": {}},
    }
    replies, stderr, _ = _converse(
        ["-c", _SHOUTING_SERVER, str(tmp_path / "out")], [*_INITIALIZE, call], tmp_path
    )
    assert replies[2]["result"]["structuredContent"] == {"status": "ok"}
    assert "stray-line" in stderr


def test_mcp_run_serves_stdio_and_exits_cleanly(tmp_path: Path) -> None:
    listing = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    replies, _, code = _converse(
        ["-c", _CLI, "mcp", "run", "--no-spend"], [*_INITIALIZE, listing], tmp_path
    )
    assert replies[1]["result"]["serverInfo"]["name"] == "musectl"
    names = {tool["name"] for tool in replies[2]["result"]["tools"]}
    assert "musectl_get_credits" in names
    assert code == 0
    assert not (tmp_path / "musectl-output").exists()


def test_a_client_that_names_the_protocol_version_after_the_handshake_is_served(
    tmp_path: Path,
) -> None:
    """Claude Desktop does; ``test_handshake.py`` holds the other ways to open."""
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "musectl_docs",
            "arguments": {},
            "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"},
        },
    }
    replies, _, _ = _converse(
        ["-c", _CLI, "mcp", "run", "--no-spend"], [*_INITIALIZE, call], tmp_path
    )
    assert "result" in replies[2], replies[2]
    assert not replies[2]["result"].get("isError")


def _serve_recorder(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    from musectl.mcp import server

    served: list[Any] = []

    async def serve(mcp_server: Any) -> None:
        served.append(mcp_server)

    monkeypatch.setattr(server, "serve_stdio", serve)
    return served


def test_mcp_run_builds_the_server_with_the_options(
    tmp_path: Path, deps: Deps, monkeypatch: pytest.MonkeyPatch
) -> None:
    served = _serve_recorder(monkeypatch)
    root = tmp_path / "chosen"
    assert run(["mcp", "run", "--no-spend", "--root", str(root)], deps) == 0
    assert not root.exists()
    assert "no-spend" in served[0].instructions


def test_mcp_run_without_opt_in_disables_generation(
    tmp_path: Path, deps: Deps, monkeypatch: pytest.MonkeyPatch
) -> None:
    served = _serve_recorder(monkeypatch)
    monkeypatch.delenv("MUSECTL_MCP_SPEND", raising=False)
    assert run(["mcp", "run", "--root", str(tmp_path / "out")], deps) == 0
    assert "no-spend" in served[0].instructions


def test_server_instructions_name_spend_tools_only_when_registered(
    tmp_path: Path, deps: Deps
) -> None:
    spending = build_server(McpSettings(tmp_path / "spending", False), deps)
    no_spend = build_server(McpSettings(tmp_path / "no-spend", True), deps)
    assert spending.instructions is not None
    assert no_spend.instructions is not None
    for term in (
        "musectl_voice_tts",
        "musectl_generate_image",
        "musectl_generate_video",
        "repeat",
        "duplicate-prompt",
        "spend-limit",
    ):
        assert term in spending.instructions
        assert term not in no_spend.instructions


@pytest.mark.parametrize(
    ("value", "tools"),
    [
        (None, 12),
        ("true", 15),
        ("1", 15),
        ("yes", 15),
        ("${user_config.acknowledgeSpending}", 12),
        ("", 12),
        ("false", 12),
    ],
)
def test_the_spend_variable_decides_which_tools_are_listed(
    value: str | None,
    tools: int,
    tmp_path: Path,
    deps: Deps,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served = _serve_recorder(monkeypatch)
    monkeypatch.delenv("MUSECTL_MCP_SPEND", raising=False)
    if value is not None:
        monkeypatch.setenv("MUSECTL_MCP_SPEND", value)
    assert run(["mcp", "run", "--root", str(tmp_path / "out")], deps) == 0
    names = {tool.name for tool in asyncio.run(served[0].list_tools())}
    assert len(names) == tools
    assert len(names & SPEND_TOOLS) == tools - 12


def test_the_no_spend_note_names_both_causes_and_the_opt_in(
    tmp_path: Path, deps: Deps
) -> None:
    server = build_server(McpSettings(tmp_path / "root", True), deps)
    assert server.instructions is not None
    for term in ("--no-spend", "MUSECTL_MCP_SPEND", "`true`, `1` or `yes`"):
        assert term in server.instructions


def test_mcp_run_refuses_a_generation_limit_below_one(
    tmp_path: Path,
    deps: Deps,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    served = _serve_recorder(monkeypatch)
    argv = ["mcp", "run", "--root", str(tmp_path / "out"), "--max-generations", "0"]
    assert run([*argv, "--json"], deps) == 2
    assert served == []
    body = json.loads(capsys.readouterr().out)
    assert body["error"]["type"].endswith("#invalid-input")


def test_the_generation_cap_is_ten_by_default() -> None:
    args = build_parser().parse_args(["mcp", "run"])
    assert args.max_generations == 10


def test_mcp_run_keeps_the_profile_it_started_on(tmp_path, monkeypatch, deps) -> None:
    import argparse
    from dataclasses import replace

    from musectl import configurator
    from musectl.cli import mcp as mcp_cli
    from musectl.mcp import server as mcp_server

    home = tmp_path / "home"
    for name in ("work", "denon82"):
        (home / f"profile_{name}").mkdir(parents=True)
    monkeypatch.setenv("MUSECTL_HOME", str(home))
    seen: list[str] = []

    async def serve(_server: object) -> None:
        # `musectl auth use denon82` in a terminal while the server runs
        monkeypatch.setenv("MUSECTL_PROFILE", "denon82")
        seen.append(configurator.profile())

    monkeypatch.setattr(mcp_server, "serve_stdio", serve)
    args = argparse.Namespace(
        root=tmp_path / "out", no_spend=True, max_generations=1, no_content_reads=False
    )
    asyncio.run(mcp_cli._run(args, replace(deps, profile="work")))
    assert seen == ["work"]
