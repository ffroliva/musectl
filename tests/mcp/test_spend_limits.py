"""The owner's limits (``MUSECTL_NO_SPEND``, ``MUSECTL_MAX_GENERATIONS``) bind the tools."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from musectl.adapters.history_sqlite import VERSION, SqliteHistory
from musectl.cli import Deps, run
from musectl.domain.history import RunStart
from musectl.domain.media import MediaKind
from musectl.domain.problem import generation_timeout
from musectl.mcp.server import McpSettings, build_server
from musectl.mcp.spend_tools import ASK_THE_PERSON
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
    assert gateway.turns == []


def test_a_limit_without_history_is_refused_without_advice_to_lift_it(
    gateway: FakeGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MAX_GENERATIONS", "5")
    deps = Deps(gateway, nullcontext, MemoryHistory("off"))

    body = _call(deps, tmp_path / "root", VOICE)

    assert _slug(body) == "invalid-input"
    assert "MUSECTL_HISTORY" in body["error"]["detail"]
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


def test_a_repeat_lifts_no_limit(
    deps: Deps, gateway: FakeGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MAX_GENERATIONS", "1")
    assert _slug(_call(deps, tmp_path / "root", VOICE)) is None
    repeat = {**VOICE, "repeat": True}
    assert _slug(_call(deps, tmp_path / "root", repeat)) == "spend-limit"
    assert len(gateway.turns) == 1


def _env(key: str, value: str) -> Callable[[Path, pytest.MonkeyPatch], None]:
    return lambda _path, monkeypatch: monkeypatch.setenv(key, value)


def _sql(statement: str) -> Callable[[Path, pytest.MonkeyPatch], None]:
    def damage(path: Path, _monkeypatch: pytest.MonkeyPatch) -> None:
        connection = sqlite3.connect(path)
        connection.execute(statement)
        connection.commit()
        connection.close()

    return damage


def _corrupt(path: Path, _monkeypatch: pytest.MonkeyPatch) -> None:
    path.write_bytes(b"not a database" * 100)


def _uncertain(path: Path, _monkeypatch: pytest.MonkeyPatch) -> None:
    SqliteHistory(path, "store").start(
        RunStart("voice tts", MediaKind.AUDIO, VOICE["text"], "cli")
    )


# A trigger makes only the new row fail: reading still works.
_READ_ONLY = (
    "CREATE TRIGGER stop BEFORE INSERT ON runs BEGIN SELECT RAISE(ABORT, 'no'); END"
)


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_env("MUSECTL_NO_SPEND", "true"), id="no-spend"),
        pytest.param(_env("MUSECTL_NO_SPEND", "maybe"), id="unreadable setting"),
        pytest.param(_env("MUSECTL_MAX_GENERATIONS", "1"), id="cap"),
        pytest.param(_uncertain, id="duplicate"),
        pytest.param(_corrupt, id="corrupt history"),
        pytest.param(_sql(f"PRAGMA user_version = {VERSION + 1}"), id="newer history"),
        pytest.param(_sql(_READ_ONLY), id="unrecorded run"),
    ],
)
@pytest.mark.parametrize("repeat", [False, True])
def test_every_refusal_by_a_limit_or_its_record_sends_the_agent_to_the_person(
    prepare: Callable[[Path, pytest.MonkeyPatch], None],
    repeat: bool,
    gateway: FakeGateway,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    history = SqliteHistory(tmp_path / "history.db", "store")
    deps = Deps(gateway, nullcontext, history)
    assert run([*CLI, "--out-dir", str(tmp_path)], deps) == 0
    prepare(history.path, monkeypatch)

    body = _call(deps, tmp_path / "root", {**VOICE, "repeat": repeat})

    if prepare is _uncertain and repeat:  # the one thing that a repeat permits
        assert _slug(body) is None
        return
    assert body["error"]["remediation"] == ASK_THE_PERSON
    detail = body["error"]["detail"].lower()
    assert not any(word in detail for word in ("--repeat", "unset", "raise", "clear"))
    assert len(gateway.turns) == 1


def test_the_limit_of_the_server_sends_the_agent_to_the_person(
    deps: Deps, tmp_path: Path
) -> None:
    async def go() -> dict[str, Any]:
        settings = McpSettings(tmp_path / "root", False, 1)
        async with Client(build_server(settings, deps)) as client:
            await client.call_tool("musectl_voice_tts", VOICE)
            other = {**VOICE, "text": "another text"}
            result = await client.call_tool("musectl_voice_tts", other)
            assert result.structured_content
            return result.structured_content

    body = asyncio.run(go())
    assert _slug(body) == "spend-limit"
    assert body["error"]["remediation"] == ASK_THE_PERSON
