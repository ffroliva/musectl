"""Offline schema contract for every MCP mode.

Directories and clients read the default schema first, so the exact tool set
of each mode is pinned here: default (read-only), explicit generation opt-in,
no-spend, no-content-reads, and both restrictions together. Nothing here
contacts muse.ai or spends quota; the servers are built in memory.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp.server import MCPServer

from musectl.cli import Deps
from musectl.mcp.server import CONTENT_READ_TOOLS, McpSettings, build_server
from musectl.mcp.spend_tools import SPEND_TOOLS

READ_ONLY_TOOLS = {
    "musectl_get_credits",
    "musectl_auth_status",
    "musectl_list_voices",
    "musectl_docs",
    "musectl_history",
    "musectl_list_conversations",
    "musectl_show_transcript",
    "musectl_list_chat_media",
    "musectl_list_library",
    "musectl_list_files",
    "musectl_search",
    "musectl_show_feed",
}

# property -> (JSON types, default). A default of ... means the schema carries
# no default member: the argument is required.
_NO_DEFAULT = ...
_OPTIONAL_TEXT = ({"string", "null"}, None)
_OPTIONAL_LIST = ({"array", "null"}, None)
SCHEMAS: dict[str, dict[str, tuple[set[str], Any]]] = {
    "musectl_get_credits": {},
    "musectl_auth_status": {},
    "musectl_list_voices": {
        "gender": _OPTIONAL_TEXT,
        "accent": _OPTIONAL_TEXT,
        "tone": _OPTIONAL_TEXT,
        "search": _OPTIONAL_TEXT,
        "limit": ({"integer"}, 50),
        "refresh": ({"boolean"}, False),
    },
    "musectl_docs": {"topic": _OPTIONAL_TEXT, "search": _OPTIONAL_TEXT},
    "musectl_history": {
        "limit": ({"integer"}, 20),
        "failed_only": ({"boolean"}, False),
        "run_id": ({"integer", "null"}, None),
    },
    "musectl_list_conversations": {
        "limit": ({"integer"}, 20),
        "cached": ({"boolean"}, False),
    },
    "musectl_show_transcript": {
        "conversation": _OPTIONAL_TEXT,
        "limit": ({"integer"}, 20),
        "cached": ({"boolean"}, False),
    },
    "musectl_list_chat_media": {
        "chat": _OPTIONAL_TEXT,
        "since": _OPTIONAL_TEXT,
        "type": _OPTIONAL_LIST,
        "ext": _OPTIONAL_LIST,
    },
    "musectl_list_library": {
        "view": ({"string"}, "images"),
        "ext": _OPTIONAL_LIST,
        "limit": ({"integer"}, 20),
    },
    "musectl_list_files": {"path": ({"string"}, "")},
    "musectl_search": {
        "text": ({"string"}, _NO_DEFAULT),
        "chat": _OPTIONAL_TEXT,
        "limit": ({"integer"}, 20),
    },
    "musectl_show_feed": {
        "since": _OPTIONAL_TEXT,
        "limit": ({"integer"}, 20),
    },
    "musectl_voice_tts": {
        "text": ({"string"}, _NO_DEFAULT),
        "voice": _OPTIONAL_TEXT,
        "speakers": _OPTIONAL_LIST,
        "out_file": _OPTIONAL_TEXT,
        "out_dir": _OPTIONAL_TEXT,
        "cost": ({"boolean"}, False),
        "repeat": ({"boolean"}, False),
        "chat": ({"string"}, "main"),
    },
    "musectl_generate_image": {
        "prompt": ({"string"}, _NO_DEFAULT),
        "refs": _OPTIONAL_LIST,
        "aspect": _OPTIONAL_TEXT,
        "out_file": _OPTIONAL_TEXT,
        "out_dir": _OPTIONAL_TEXT,
        "cost": ({"boolean"}, False),
        "repeat": ({"boolean"}, False),
        "chat": ({"string"}, "main"),
    },
    "musectl_generate_video": {
        "prompt": ({"string"}, _NO_DEFAULT),
        "mode": ({"string"}, "t2v"),
        "refs": _OPTIONAL_LIST,
        "aspect": _OPTIONAL_TEXT,
        "out_file": _OPTIONAL_TEXT,
        "out_dir": _OPTIONAL_TEXT,
        "cost": ({"boolean"}, False),
        "repeat": ({"boolean"}, False),
        "chat": ({"string"}, "main"),
    },
}

REQUIRED = {
    "musectl_search": {"text"},
    "musectl_voice_tts": {"text"},
    "musectl_generate_image": {"prompt"},
    "musectl_generate_video": {"prompt"},
}


def _tools(server: MCPServer) -> dict[str, Any]:
    return {tool.name: tool for tool in asyncio.run(server.list_tools())}


def _types(schema: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    value = schema.get("type")
    if isinstance(value, str):
        found.add(value)
    elif isinstance(value, list):
        found.update(item for item in value if isinstance(item, str))
    for key in ("anyOf", "oneOf"):
        for branch in schema.get(key, []):
            if isinstance(branch, dict):
                found |= _types(branch)
    return found


@pytest.mark.parametrize(
    ("no_spend", "no_content_reads", "expected"),
    [
        (True, False, READ_ONLY_TOOLS),
        (False, False, READ_ONLY_TOOLS | SPEND_TOOLS),
        (True, True, READ_ONLY_TOOLS - set(CONTENT_READ_TOOLS)),
        (False, True, (READ_ONLY_TOOLS - set(CONTENT_READ_TOOLS)) | SPEND_TOOLS),
    ],
)
def test_each_mode_offers_exactly_its_tools(
    no_spend: bool,
    no_content_reads: bool,
    expected: set[str],
    tmp_path: Path,
    deps: Deps,
) -> None:
    settings = McpSettings(
        tmp_path / "out", no_spend=no_spend, no_content_reads=no_content_reads
    )
    assert set(_tools(build_server(settings, deps))) == expected


def test_the_default_schema_is_read_only_and_says_so(
    tmp_path: Path, deps: Deps
) -> None:
    # The schema a directory shows before any opt-in: no generation tool, and
    # no description that promises one.
    tools = _tools(build_server(McpSettings(tmp_path / "out", no_spend=True), deps))
    assert set(tools) == READ_ONLY_TOOLS
    for tool in tools.values():
        assert tool.description
        assert "Spends Muse quota" not in (tool.description or "")


def test_generation_tools_name_the_quota_they_spend(
    tmp_path: Path, deps: Deps
) -> None:
    tools = _tools(build_server(McpSettings(tmp_path / "out", no_spend=False), deps))
    for name in SPEND_TOOLS:
        assert "Spends Muse quota" in (tools[name].description or "")


def test_every_tool_schema_matches_the_contract(tmp_path: Path, deps: Deps) -> None:
    tools = _tools(build_server(McpSettings(tmp_path / "out", no_spend=False), deps))
    assert set(tools) == set(SCHEMAS)
    for name, expected in SCHEMAS.items():
        schema = tools[name].input_schema
        properties = schema.get("properties", {})
        assert set(properties) == set(expected), name
        assert set(schema.get("required", [])) == REQUIRED.get(name, set()), name
        for prop, (types, default) in expected.items():
            assert _types(properties[prop]) == types, f"{name}.{prop}"
            if default is _NO_DEFAULT:
                assert "default" not in properties[prop], f"{name}.{prop}"
            else:
                assert properties[prop].get("default") == default, f"{name}.{prop}"
            if "array" in types:
                items = properties[prop].get("items", {})
                if not items:  # an anyOf branch may carry the array shape
                    branches = properties[prop].get("anyOf", [])
                    items = next(
                        (b.get("items", {}) for b in branches if b.get("items")), {}
                    )
                assert items.get("type") == "string", f"{name}.{prop}"


@pytest.mark.parametrize(
    ("settings", "omitted"),
    [
        ({"no_spend": True}, sorted(SPEND_TOOLS)),
        ({"no_spend": False, "no_content_reads": True}, sorted(CONTENT_READ_TOOLS)),
    ],
)
def test_an_omitted_tool_is_refused_by_name_in_every_mode(
    settings: dict[str, Any],
    omitted: list[str],
    tmp_path: Path,
    deps: Deps,
) -> None:
    server = build_server(McpSettings(tmp_path / "out", **settings), deps)

    async def go() -> list[bool]:
        async with Client(server) as client:
            return [
                (await client.call_tool(name, {})).is_error for name in omitted
            ]

    assert asyncio.run(go()) == [True] * len(omitted)
