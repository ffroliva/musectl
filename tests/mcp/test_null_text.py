"""Agents write ``"null"`` for an optional text argument they mean to leave out."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from mcp import Client

from musectl.cli import Deps
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory


def _deps(gateway: FakeGateway) -> Deps:
    return Deps(gateway, nullcontext, MemoryHistory())


def test_a_null_voice_is_refused_before_anything_is_sent(
    gateway: FakeGateway, tmp_path: Path
) -> None:
    async def go() -> Any:
        server = build_server(McpSettings(tmp_path, False), _deps(gateway))
        async with Client(server) as client:
            return await client.call_tool(
                "musectl_voice_tts", {"text": "Hi", "voice": "null"}
            )

    result = asyncio.run(go())

    assert gateway.turns == []
    assert result.is_error
    assert result.structured_content["error"]["type"].endswith("#invalid-input")


def test_every_optional_text_argument_reads_null_as_not_given(
    gateway: FakeGateway, tmp_path: Path
) -> None:
    server = build_server(McpSettings(tmp_path, False), _deps(gateway))
    seen: dict[str, Any] = {}
    for tool in server._tool_manager.list_tools():
        fields = tool.parameters.get("properties", {})
        kinds = {
            name: {kind.get("type") for kind in field.get("anyOf", [field])}
            for name, field in fields.items()
        }
        optional = [name for name, kind in kinds.items() if kind == {"string", "null"}]
        required = dict.fromkeys(tool.parameters.get("required", []), "x")
        got = tool.fn_metadata.validate_arguments(
            required | dict.fromkeys(optional, "null")
        )
        seen |= {f"{tool.name}.{name}": got[name] for name in optional}

    assert "musectl_voice_tts.voice" in seen
    assert {name for name, value in seen.items() if value is not None} == set()
