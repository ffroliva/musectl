"""The conversation read tools return what ``musectl chat ... --json`` prints."""

from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from mcp import Client
from mcp.types import CallToolResult

from musectl.adapters.sqlite import CacheStore
from musectl.application.ports import LibraryPort
from musectl.cli import Deps, run
from musectl.domain.conversation import MediaLink
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway
from tests.fake_conversations import FakeConversations, message, row
from tests.memory_history import MemoryHistory


@pytest.fixture
def chat_deps(tmp_path: Path, gateway: FakeGateway) -> Deps:
    port = FakeConversations(
        [row("s-1", "One", pinned=True)],
        (
            message("m1", 3, media=(MediaLink("image", "workspace/a.png"),)),
            message("m2", 8),
        ),
    )
    store = CacheStore(tmp_path / "cache.db", "store")
    return Deps(
        gateway,
        nullcontext,
        MemoryHistory(),
        conversations=port,
        session=port,
        cache=lambda: store,
        library=cast(LibraryPort, _EmptyLibrary()),
    )


class _EmptyLibrary:
    def session(self):
        return nullcontext()

    async def read_bytes(self, ref, max_bytes):
        raise AssertionError("the list tool must not download")


def _call(
    tmp_path: Path, deps: Deps, name: str, arguments: dict[str, Any]
) -> CallToolResult:
    server = build_server(McpSettings(tmp_path / "out", no_spend=False), deps)

    async def go() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(go())


def test_parameters_are_listed(tmp_path: Path, chat_deps: Deps) -> None:
    server = build_server(McpSettings(tmp_path / "out", no_spend=False), chat_deps)

    async def go() -> dict[str, set[str]]:
        async with Client(server) as client:
            return {
                t.name: set(t.input_schema.get("properties", {}))
                for t in (await client.list_tools()).tools
            }

    tools = asyncio.run(go())
    assert tools["musectl_list_conversations"] == {"limit", "cached"}
    assert tools["musectl_show_transcript"] == {"conversation", "limit", "cached"}
    assert tools["musectl_list_chat_media"] == {"chat", "since", "type", "ext"}


def test_chat_media_tool_lists_without_download(
    tmp_path: Path, chat_deps: Deps
) -> None:
    result = _call(tmp_path, chat_deps, "musectl_list_chat_media", {})
    assert not result.is_error
    media = (result.structured_content or {})["media"]
    assert media[0]["message_id"] == "m1"


@pytest.mark.parametrize(
    ("tool", "arguments", "argv"),
    [
        ("musectl_list_conversations", {}, ["chat", "list"]),
        ("musectl_list_conversations", {"limit": 1}, ["chat", "list", "--limit", "1"]),
        ("musectl_show_transcript", {}, ["chat", "show"]),
        (
            "musectl_show_transcript",
            {"conversation": "s-1", "limit": 1},
            ["chat", "show", "s-1", "--limit", "1"],
        ),
    ],
)
def test_tools_return_the_cli_json(
    tool: str,
    arguments: dict[str, Any],
    argv: list[str],
    tmp_path: Path,
    chat_deps: Deps,
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = _call(tmp_path, chat_deps, tool, arguments)
    assert not result.is_error
    run([*argv, "--json"], chat_deps)
    assert result.structured_content == json.loads(capsys.readouterr().out)


def test_cached_reads_come_from_the_cache(tmp_path: Path, chat_deps: Deps) -> None:
    _call(tmp_path, chat_deps, "musectl_show_transcript", {"conversation": "s-1"})
    port = chat_deps.conversations
    assert isinstance(port, FakeConversations)
    seen = list(port.calls)
    result = _call(
        tmp_path,
        chat_deps,
        "musectl_show_transcript",
        {"conversation": "s-1", "cached": True},
    )
    assert [m["id"] for m in (result.structured_content or {})["messages"]] == [
        "m1",
        "m2",
    ]
    assert port.calls == seen


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("musectl_list_conversations", {"limit": 0}),
        ("musectl_show_transcript", {"conversation": "bad id!"}),
    ],
)
def test_bad_arguments_are_invalid_input(
    tool: str, arguments: dict[str, Any], tmp_path: Path, chat_deps: Deps
) -> None:
    result = _call(tmp_path, chat_deps, tool, arguments)
    assert result.is_error
    assert (result.structured_content or {})["error"]["type"].endswith("#invalid-input")


def test_without_a_noise_port_the_tool_says_so(tmp_path: Path, deps: Deps) -> None:
    result = _call(tmp_path, deps, "musectl_list_conversations", {})
    assert result.is_error
    assert "Noise transport" in (result.structured_content or {})["error"]["detail"]


def test_search_tool_returns_the_cli_json_offline(
    tmp_path: Path, chat_deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["chat", "show"], chat_deps) == 0
    capsys.readouterr()
    port = chat_deps.conversations
    assert isinstance(port, FakeConversations)
    calls = list(port.calls)
    result = _call(
        tmp_path, chat_deps, "musectl_search", {"text": "hello", "chat": "main"}
    )
    assert not result.is_error
    assert port.calls == calls
    run(["search", "hello", "--chat", "main", "--json"], chat_deps)
    expected = json.loads(capsys.readouterr().out)
    assert result.structured_content == expected
    assert [hit["message_id"] for hit in expected["hits"]] == ["m1", "m2"]


def test_search_tool_refuses_a_nul_in_the_text(tmp_path: Path, chat_deps: Deps) -> None:
    result = _call(tmp_path, chat_deps, "musectl_search", {"text": "fox\x00"})
    assert result.is_error
    assert "control characters" in json.dumps(result.structured_content)


def test_offline_tools_run_when_server_has_a_set_transport(
    tmp_path: Path, chat_deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["chat", "list"], chat_deps) == 0
    assert run(["chat", "show"], chat_deps) == 0
    capsys.readouterr()
    flagged = replace(chat_deps, transport="noise", transport_flag="noise")

    search_result = _call(
        tmp_path, flagged, "musectl_search", {"text": "hello", "chat": "main"}
    )
    assert not search_result.is_error
    assert [
        hit["message_id"] for hit in (search_result.structured_content or {})["hits"]
    ] == ["m1", "m2"]

    list_result = _call(
        tmp_path, flagged, "musectl_list_conversations", {"cached": True}
    )
    assert not list_result.is_error

    show_result = _call(tmp_path, flagged, "musectl_show_transcript", {"cached": True})
    assert not show_result.is_error
