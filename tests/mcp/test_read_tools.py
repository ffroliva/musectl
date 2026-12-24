"""The read-only tools, through an in-memory MCP client."""

from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp.types import CallToolResult

from musectl import configurator
from musectl.cli import Deps, run
from musectl.domain.history import RunOutcome, RunStart
from musectl.domain.media import MediaKind
from musectl.domain.problem import not_logged_in
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway

READ_TOOLS = {
    "musectl_get_credits",
    "musectl_auth_status",
    "musectl_list_voices",
    "musectl_docs",
    "musectl_history",
    "musectl_list_conversations",
    "musectl_show_transcript",
    "musectl_search",
    "musectl_show_feed",
    "musectl_voice_tts",
    "musectl_generate_image",
    "musectl_generate_video",
    "musectl_list_library",
    "musectl_list_files",
    "musectl_list_chat_media",
}


@pytest.fixture
def home_deps(gateway: FakeGateway) -> Deps:
    """Deps whose history is the database ``musectl history list`` reads."""
    return Deps(gateway, nullcontext, configurator.history())


def _server(tmp_path: Path, deps: Deps) -> MCPServer:
    return build_server(McpSettings(tmp_path / "out", no_spend=False), deps)


def _call(server: MCPServer, name: str, arguments: dict[str, Any]) -> CallToolResult:
    async def go() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(go())


def _cli_json(argv: list[str], deps: Deps, capsys: pytest.CaptureFixture[str]) -> Any:
    run([*argv, "--json"], deps)
    return json.loads(capsys.readouterr().out)


def test_read_tools_answer_when_the_root_cannot_be_created(
    tmp_path: Path, deps: Deps
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    server = build_server(McpSettings(blocker / "out", no_spend=False), deps)
    result = _call(server, "musectl_docs", {})
    assert not result.is_error
    assert not (blocker / "out").exists()


def test_wrong_argument_type_is_an_sdk_text_error(tmp_path: Path, deps: Deps) -> None:
    # The SDK checks argument types before the tool runs: no problem object.
    result = _call(_server(tmp_path, deps), "musectl_history", {"limit": "ten"})
    assert result.is_error
    assert result.structured_content is None
    text = result.content[0].text  # type: ignore[union-attr]
    assert text.startswith("Error executing tool musectl_history:")
    assert "limit" in text


def test_tools_list_shows_the_read_tools_and_their_parameters(
    tmp_path: Path, deps: Deps
) -> None:
    async def go() -> dict[str, set[str]]:
        async with Client(_server(tmp_path, deps)) as client:
            listed = await client.list_tools()
        return {
            tool.name: set(tool.input_schema.get("properties", {}))
            for tool in listed.tools
        }

    tools = asyncio.run(go())
    assert set(tools) == READ_TOOLS
    assert tools["musectl_docs"] == {"topic", "search"}
    assert tools["musectl_history"] == {"limit", "failed_only", "run_id"}
    assert tools["musectl_list_library"] == {"view", "ext", "limit"}
    assert tools["musectl_list_files"] == {"path"}
    assert tools["musectl_search"] == {"text", "chat", "limit"}
    assert tools["musectl_voice_tts"] == {
        "text",
        "voice",
        "speakers",
        "out_file",
        "out_dir",
        "cost",
        "repeat",
        "chat",
    }
    assert tools["musectl_generate_image"] == {
        "prompt",
        "refs",
        "aspect",
        "out_file",
        "out_dir",
        "cost",
        "repeat",
        "chat",
    }
    assert tools["musectl_generate_video"] == {
        "prompt",
        "mode",
        "refs",
        "aspect",
        "out_file",
        "out_dir",
        "cost",
        "repeat",
        "chat",
    }


@pytest.mark.parametrize(
    ("tool", "arguments", "argv"),
    [
        ("musectl_get_credits", {}, ["credits"]),
        ("musectl_auth_status", {}, ["auth", "status"]),
        ("musectl_docs", {}, ["docs"]),
        ("musectl_docs", {"topic": "usage"}, ["docs", "usage"]),
        ("musectl_docs", {"search": "aspect"}, ["docs", "--search", "aspect"]),
        ("musectl_history", {}, ["history", "list"]),
        (
            "musectl_history",
            {"limit": 1, "failed_only": True},
            ["history", "list", "--limit", "1", "--failed"],
        ),
    ],
)
def test_read_tools_return_json_objects(
    tool: str,
    arguments: dict[str, Any],
    argv: list[str],
    tmp_path: Path,
    home_deps: Deps,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home_deps.history.start(RunStart("voice tts", MediaKind.AUDIO, "hello", "cli"))
    result = _call(_server(tmp_path, home_deps), tool, arguments)
    assert not result.is_error
    assert result.structured_content == _cli_json(argv, home_deps, capsys)
    assert json.loads(result.content[0].text) == result.structured_content  # type: ignore[union-attr]


def test_the_history_tool_with_a_run_id_returns_the_record_of_history_show(
    tmp_path: Path, home_deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    run = RunStart("voice tts", MediaKind.AUDIO, "hello", "cli")
    run_id = home_deps.history.start(run)
    unknown = _call(_server(tmp_path, home_deps), "musectl_history", {"run_id": 99})
    assert unknown.is_error
    assert run_id is not None
    home_deps.history.finish(
        run_id,
        RunOutcome(
            "ok", None, None, "a.mp3", "mp3", 9, None, None, 1.0, 2.0, None, None
        ),
    )
    result = _call(_server(tmp_path, home_deps), "musectl_history", {"run_id": run_id})
    shown = _cli_json(["history", "show", str(run_id)], home_deps, capsys)
    assert result.structured_content == shown


def test_list_voices_tool_returns_the_cli_object(
    tmp_path: Path, home_deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    from dataclasses import replace
    from datetime import UTC, datetime

    from musectl.adapters.voice_store import JsonVoiceStore
    from musectl.domain.voice import Voice, VoiceCatalog

    store = JsonVoiceStore(tmp_path / "voices.json")
    store.save(
        VoiceCatalog(
            datetime(2026, 12, 16, tzinfo=UTC),
            (Voice("avocado_v2:a", "Aria", "Feminine", "British", "Warm", "bright"),),
        )
    )
    deps = replace(home_deps, voice_store=lambda: store)

    result = _call(_server(tmp_path, deps), "musectl_list_voices", {"gender": "F"})

    assert not result.is_error
    assert result.structured_content == _cli_json(
        ["voice", "list", "--gender", "F"], deps, capsys
    )
    assert (result.structured_content or {})["voices"][0]["name"] == "Aria"


def test_history_tool_reads_the_injected_history(tmp_path: Path, deps: Deps) -> None:
    deps.history.start(RunStart("voice tts", MediaKind.AUDIO, "hello", "mcp"))
    result = _call(_server(tmp_path, deps), "musectl_history", {})
    runs = (result.structured_content or {})["runs"]
    assert [(r["command"], r["source"]) for r in runs] == [("voice tts", "mcp")]


def _failure(result: CallToolResult) -> dict[str, Any]:
    assert result.is_error
    body = result.structured_content
    assert body is not None
    assert body["status"] == "fail"
    assert json.loads(result.content[0].text) == body  # type: ignore[union-attr]
    return body["error"]


def test_failure_is_problem_object(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    gateway.error = not_logged_in("no session")
    error = _failure(_call(_server(tmp_path, deps), "musectl_get_credits", {}))
    assert error == not_logged_in("no session").problem.to_dict()


def test_auth_status_failure_when_signed_out(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    gateway.logged_in = False
    error = _failure(_call(_server(tmp_path, deps), "musectl_auth_status", {}))
    assert error["type"].endswith("#not-logged-in")


@pytest.mark.parametrize("view", ["files", "Images"])
def test_library_view_is_validated_before_opening_a_session(
    view: str, tmp_path: Path, deps: Deps
) -> None:
    from dataclasses import replace

    from tests.fake_library import FakeLibrary

    port = FakeLibrary()
    result = _call(
        _server(tmp_path, replace(deps, library=port)),
        "musectl_list_library",
        {"view": view},
    )
    error = _failure(result)
    assert error["type"].endswith("#invalid-input")
    assert "images, videos, audio, documents, spaces, podcasts" in error["detail"]
    assert port.sessions == 0


@pytest.mark.parametrize(
    "arguments",
    [{"topic": "usage", "search": "aspect"}, {"limit": -1}],
    ids=["docs-topic-and-search", "history-negative-limit"],
)
def test_bad_arguments_are_invalid_input(
    arguments: dict[str, Any], tmp_path: Path, deps: Deps
) -> None:
    tool = "musectl_docs" if "topic" in arguments else "musectl_history"
    error = _failure(_call(_server(tmp_path, deps), tool, arguments))
    assert error["type"].endswith("#invalid-input")


def test_unexpected_error_names_class_only(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    leak = "https://www.meta.ai/c/0123-secret-chat D:/private/.musectl"
    gateway.error = RuntimeError(leak)
    result = _call(_server(tmp_path, deps), "musectl_get_credits", {})
    error = _failure(result)
    assert error["type"].endswith("#unexpected")
    assert error["detail"] == "RuntimeError"
    wire = result.model_dump_json()
    assert "secret" not in wire
    assert ".musectl" not in wire


def test_mcp_tool_call_resets_budget(tmp_path: Path, deps: Deps) -> None:
    from dataclasses import replace

    from musectl.domain.problem import MuseProblem
    from tests.pacing import quiet_pacer

    pacer = quiet_pacer(budget=2)

    async def one_request() -> None:
        await pacer.wait_turn()
        pacer.mark_done()

    for _ in range(2):  # the process-wide budget is used up
        asyncio.run(one_request())
    server = _server(tmp_path, replace(deps, pacer=pacer))

    @server.tool(name="probe")
    async def probe() -> str:
        await one_request()
        return "sent"

    async def two_calls() -> list[bool]:
        async with Client(server) as client:
            return [(await client.call_tool("probe", {})).is_error for _ in range(2)]

    assert asyncio.run(two_calls()) == [False, False]
    pending = one_request()
    with pytest.raises(MuseProblem):  # no call refilled the process-wide budget
        asyncio.run(pending)


def test_chat_media_tool_lists_cached_unknown_and_truncation_fields(
    tmp_path: Path, deps: Deps
) -> None:
    from dataclasses import replace

    from musectl.domain.conversation import MediaLink
    from tests.fake_conversations import FakeConversations, message

    port = FakeConversations(
        messages=(
            message(
                "m1",
                1,
                media=(
                    MediaLink("image", "https://cdn.example/a.png"),
                    MediaLink("image", "workspace/a.png"),
                ),
            ),
        ),
        more=True,
    )
    result = _call(
        _server(tmp_path, replace(deps, conversations=port, library=None)),
        "musectl_list_chat_media",
        {},
    )
    assert not result.is_error
    assert result.structured_content == {
        "media": [
            {
                "message_id": "m1",
                "kind": "image",
                "name": "a.png",
                "created_at": "2026-12-01T09:30:00+00:00",
            }
        ],
        "saved": [],
        "skipped": [],
        "conflicts": [],
        "failed": [],
        "unknown": 1,
        "truncated": True,
        "stopped": False,
        "remaining": [],
    }


@pytest.mark.parametrize(("since", "listed"), [("2026-12-01", 1), ("2026-12-02", 0)])
def test_list_chat_media_accepts_a_plain_date(
    tmp_path: Path, deps: Deps, since: str, listed: int
) -> None:
    from dataclasses import replace

    from musectl.domain.conversation import MediaLink
    from tests.fake_conversations import FakeConversations, message

    # The message is dated 2026-12-01 09:30 UTC.
    port = FakeConversations(
        messages=(message("m1", 1, media=(MediaLink("image", "workspace/a.png"),)),)
    )
    result = _call(
        _server(tmp_path, replace(deps, conversations=port, library=None)),
        "musectl_list_chat_media",
        {"since": since},
    )
    assert not result.is_error
    assert result.structured_content is not None
    assert len(result.structured_content["media"]) == listed


def test_show_transcript_reads_main_as_the_main_chat(
    tmp_path: Path, deps: Deps
) -> None:
    from dataclasses import replace

    from tests.fake_conversations import FakeConversations, message

    port = FakeConversations(messages=(message("m1", 1),))
    result = _call(
        _server(tmp_path, replace(deps, conversations=port)),
        "musectl_show_transcript",
        {"conversation": "main"},
    )
    assert not result.is_error
    assert all(call[1] is None for call in port.calls if call[0] == "transcript")
