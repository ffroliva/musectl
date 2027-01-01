"""Agents write ``"null"`` for an optional text argument they mean to leave out."""

from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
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


def _read(gateway: FakeGateway, root: Path, value: str) -> dict[str, Any]:
    """What each optional text argument of each tool becomes when ``value`` is sent."""
    server = build_server(McpSettings(root, False), _deps(gateway))
    seen: dict[str, Any] = {}
    for tool in server._tool_manager.list_tools():
        kinds = {
            name: {kind.get("type") for kind in field.get("anyOf", [field])}
            for name, field in tool.parameters.get("properties", {}).items()
        }
        optional = [name for name, kind in kinds.items() if kind == {"string", "null"}]
        required = dict.fromkeys(tool.parameters.get("required", []), "x")
        got = tool.fn_metadata.validate_arguments(
            required | dict.fromkeys(optional, value)
        )
        seen |= {f"{tool.name}.{name}": got[name] for name in optional}
    assert "musectl_voice_tts.voice" in seen
    return seen


def test_every_optional_text_argument_reads_null_as_not_given(
    gateway: FakeGateway, tmp_path: Path
) -> None:
    assert set(_read(gateway, tmp_path, "null").values()) == {None}


@pytest.mark.parametrize("value", ["[]", "{}", "[1]", "Null", "nullify", ""])
def test_any_other_text_arrives_as_it_was_sent(
    gateway: FakeGateway, tmp_path: Path, value: str
) -> None:
    assert set(_read(gateway, tmp_path, value).values()) == {value}
