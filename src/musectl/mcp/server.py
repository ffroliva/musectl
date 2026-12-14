"""The MCP server: settings, instructions and stdio.

Stdout carries the JSON-RPC stream, so nothing else may write to it: once the
transport holds the real stdout, ``sys.stdout`` points at stderr.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

from mcp.server import MCPServer

from musectl.cli import Deps

INSTRUCTIONS = """\
musectl drives the muse.ai chat in a headless browser with the user's saved session.
Use these tools, not shell `musectl` commands.

- Status: `musectl_auth_status`, `musectl_get_credits`. Neither spends quota.
- Reference, offline: `musectl_docs` (no argument lists the topics), `musectl_list_voices`,
  `musectl_history` (recent runs).

Tools that run successfully or are refused by musectl return the matching JSON object or
problem envelope. Follow `error.remediation`, and read `musectl_docs` with topic `problems`
for its `type`. A timed out generation may have reached the chat: never call it again without
checking `musectl_history` and the chat. Signing in needs a person: after a `not-logged-in`
failure, ask the user to run `musectl auth login` in a terminal.
"""

SPEND_INSTRUCTIONS = """
Generation tools: `musectl_voice_tts`, `musectl_generate_image` and
`musectl_generate_video`. Their `repeat` argument permits a prompt that may already
have been submitted; `duplicate-prompt` refuses a recent prompt, and `spend-limit`
reports the per-process generation limit.
"""

NO_SPEND_NOTE = (
    "\nThe operator started this server in no-spend mode (`--no-spend`): it offers no "
    "tool that generates media.\n"
)


@dataclass(frozen=True)
class McpSettings:
    root: Path  # folder for files the tools write
    no_spend: bool
    max_generations: int = 10


def build_server(settings: McpSettings, deps: Deps) -> MCPServer:
    """The server with its tools registered; ``settings.root`` is not created here."""
    from musectl.mcp import read_tools, spend_tools

    server = MCPServer(
        name="musectl",
        version=version("musectl"),
        instructions=INSTRUCTIONS
        + (NO_SPEND_NOTE if settings.no_spend else SPEND_INSTRUCTIONS),
    )
    read_tools.register(server, deps)
    spend_tools.register(server, deps, settings)
    return server


async def serve_stdio(server: MCPServer) -> None:
    """Serve ``server`` on stdin and stdout until the client closes stdin."""
    from mcp.server.stdio import stdio_server

    async with stdio_server() as (read, write):
        # Only now: the transport takes stdout only while it is still the real one.
        # Never restored, so even the closing message of ``mcp run`` stays off stdout.
        sys.stdout = sys.stderr
        # run_stdio_async offers no hook between the claim and the run.
        lowlevel = server._lowlevel_server
        await lowlevel.run(read, write, lowlevel.create_initialization_options())
