"""Every CLI leaf is represented by an MCP tool or has an explicit exemption."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Iterator
from contextlib import nullcontext
from pathlib import Path

from mcp import Client

from musectl.cli import Deps, build_parser
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

TOOL_FOR_LEAF = {
    "credits": "musectl_get_credits",
    "auth status": "musectl_auth_status",
    "voice tts": "musectl_voice_tts",
    "voice list": "musectl_list_voices",
    "image t2i": "musectl_generate_image",
    "image i2i": "musectl_generate_image",
    "video t2v": "musectl_generate_video",
    "video i2v": "musectl_generate_video",
    "video r2v": "musectl_generate_video",
    "docs": "musectl_docs",
    "history list": "musectl_history",
    "history show": "musectl_history",
    "chat list": "musectl_list_conversations",
    "chat show": "musectl_show_transcript",
    "chat media": "musectl_list_chat_media",
    "search": "musectl_search",
    "feed show": "musectl_show_feed",
    "library list": "musectl_list_library",
    "files ls": "musectl_list_files",
}
EXEMPT = {
    "voice custom create": "local names a person sets; the speech tool takes a custom name",
    "voice custom list": "local names a person sets; the speech tool takes a custom name",
    "voice custom delete": "local names a person sets; the speech tool takes a custom name",
    "voice timings-model": "downloads an optional local model; no Muse capability",
    "settings show": "account settings stay out of an agent's reach unless decided separately",
    "settings set": "account settings stay out of an agent's reach unless decided separately",
    "auth login": "needs a person and a visible window",
    "auth logout": "destructive, operator only",
    "auth list": "local profile folders; an MCP server runs on one profile",
    "auth use": "changes which account every later command uses; operator only",
    "history clear": "destructive, operator only",
    "chat sync": "writes the local cache; an operator command, not a Muse capability",
    "chat delete": "deletes a chat for good; a person confirms each deletion",
    "chat send": "sends free text to an assistant with account powers; exposing it to an agent is a separate decision",
    "feed sync": "writes the local cache; an operator command, not a Muse capability",
    "library get": "downloads files; MCP exposes listing only",
    "files get": "downloads files; MCP exposes listing only",
    "approvals list": "private account data; an agent must not read what waits for its user's approval",
    "goals list": "private account data; a tool for it needs its own opt-in",
    "goals show": "private account data; a tool for it needs its own opt-in",
    "tasks list": "private account data; a tool for it needs its own opt-in",
    "tasks runs": "private account data; a tool for it needs its own opt-in",
    "tasks pause": "changes the account; a person confirms each change",
    "tasks resume": "changes the account; a person confirms each change",
    "connectors list": "private account data; a tool for it needs its own opt-in",
    "connectors show": "private account data; a tool for it needs its own opt-in",
    "mcp run": "the server itself",
    "mcp setup": "configures a client, not a tool for one",
    "demo": "saves a bundled sample; an agent gets real results from the tools",
    "update": "replaces the running installation; a person or script runs it",
    "telemetry status": "local telemetry settings; not a Muse capability",
    "telemetry show": "local telemetry settings; not a Muse capability",
    "telemetry on": "local telemetry settings; not a Muse capability",
    "telemetry off": "local telemetry settings; not a Muse capability",
    "config set": "local configuration; not a Muse capability",
    "config get": "local configuration; not a Muse capability",
    "config unset": "local configuration; not a Muse capability",
    "config list": "local configuration; not a Muse capability",
    "config path": "local configuration; not a Muse capability",
}


def _leaves(parser: argparse.ArgumentParser, prefix: str = "") -> Iterator[str]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                path = f"{prefix} {name}".strip()
                if any(
                    isinstance(a, argparse._SubParsersAction) for a in child._actions
                ):
                    yield from _leaves(child, path)
                else:
                    yield path


def test_cli_mcp_parity() -> None:
    leaves = set(_leaves(build_parser()))
    assert set(TOOL_FOR_LEAF) | set(EXEMPT) == leaves
    assert all(EXEMPT[path] for path in leaves if path in EXEMPT)


def test_mapped_tool_names_match_server_tools_list(tmp_path: Path) -> None:
    server = build_server(
        McpSettings(tmp_path, False),
        Deps(FakeGateway(), nullcontext, MemoryHistory()),
    )

    async def listed() -> set[str]:
        async with Client(server) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    names = asyncio.run(listed())
    assert all(name in names for name in TOOL_FOR_LEAF.values())
