"""The owner's limits (``MUSECTL_NO_SPEND``, ``MUSECTL_MAX_GENERATIONS``) bind the tools."""

from __future__ import annotations

import asyncio
import re
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from musectl.cli import Deps, run
from musectl.domain.problem import generation_timeout
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

VOICE = {"text": "said by the server", "voice": "Helio"}
CLI = ["voice", "tts", "said in the terminal", "--voice", "Helio"]


def _call(deps: Deps, root: Path, arguments: dict[str, Any]) -> dict[str, Any]:
    """One call to a new server process that allows ten generations of its own."""

    async def go() -> dict[str, Any]:
        async with Client(build_server(McpSettings(root, False, 10), deps)) as client:
            result = await client.call_tool("musectl_voice_tts", arguments)
            assert result.structured_content
            return result.structured_content

    return asyncio.run(go())


def _slug(body: dict[str, Any]) -> str | None:
    error = body.get("error")
    return None if error is None else error["type"].rsplit("#", 1)[-1]


def _advises_a_bypass(body: dict[str, Any]) -> bool:
    """Whether an agent that follows the text would lift the owner's limit itself."""
    error = body["error"]
    text = f"{error['detail']} {error['remediation']}"
    return bool(
        re.search(
            r"--repeat|\b(unset|raise|set MUSECTL|start a new)\b", text, re.IGNORECASE
        )
    )


@pytest.fixture
def deps(gateway: FakeGateway) -> Deps:
    return Deps(gateway, nullcontext, MemoryHistory())


def test_runs_of_the_command_line_count_towards_the_limit_of_a_tool(
    deps: Deps, gateway: FakeGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MAX_GENERATIONS", "1")
    assert run([*CLI, "--out-dir", str(tmp_path)], deps) == 0

    body = _call(deps, tmp_path / "root", VOICE)

    assert _slug(body) == "spend-limit"
    assert "MUSECTL_MAX_GENERATIONS" in body["error"]["detail"]
    assert not _advises_a_bypass(body)
    assert len(gateway.turns) == 1


def test_runs_of_a_tool_count_for_the_command_line_and_for_the_next_server(
    deps: Deps, gateway: FakeGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MAX_GENERATIONS", "1")
    assert _slug(_call(deps, tmp_path / "root", VOICE)) is None

    assert run([*CLI, "--out-dir", str(tmp_path)], deps) == 2
    assert _slug(_call(deps, tmp_path / "root", {**VOICE, "text": "other"})) == (
        "spend-limit"
    )
    assert len(gateway.turns) == 1


def test_no_spend_set_while_the_server_runs_refuses_the_next_call(
    deps: Deps, gateway: FakeGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_NO_SPEND", "true")

    body = _call(deps, tmp_path / "root", VOICE)

    assert _slug(body) == "spend-limit"
    assert not _advises_a_bypass(body)
    assert gateway.turns == []


def test_a_limit_without_history_is_refused_without_advice_to_lift_it(
    gateway: FakeGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MAX_GENERATIONS", "5")
    deps = Deps(gateway, nullcontext, MemoryHistory("off"))

    body = _call(deps, tmp_path / "root", VOICE)

    assert _slug(body) == "invalid-input"
    assert "MUSECTL_HISTORY" in body["error"]["detail"]
    assert not _advises_a_bypass(body)
    assert gateway.turns == []


def test_repeat_sends_an_uncertain_prompt_again_and_the_run_says_so(
    deps: Deps, gateway: FakeGateway, tmp_path: Path
) -> None:
    gateway.error = generation_timeout("no result")
    assert _slug(_call(deps, tmp_path / "root", VOICE)) == "generation-timeout"
    gateway.error = None
    assert _slug(_call(deps, tmp_path / "root", VOICE)) == "duplicate-prompt"

    assert _slug(_call(deps, tmp_path / "root", {**VOICE, "repeat": True})) is None

    assert len(gateway.turns) == 2
    again, first = deps.history.runs(2, False)
    assert (again.options or {}).get("repeat") is True
    assert "repeat" not in (first.options or {})


def test_an_attempt_refused_by_the_limit_does_not_use_up_the_server_limit(
    deps: Deps, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = build_server(McpSettings(tmp_path / "root", False, 1), deps)

    async def go() -> list[bool]:
        async with Client(server) as client:
            monkeypatch.setenv("MUSECTL_NO_SPEND", "true")
            refused = await client.call_tool("musectl_voice_tts", VOICE)
            monkeypatch.delenv("MUSECTL_NO_SPEND")
            sent = await client.call_tool("musectl_voice_tts", VOICE)
            return [bool(refused.is_error), bool(sent.is_error)]

    assert asyncio.run(go()) == [True, False]
