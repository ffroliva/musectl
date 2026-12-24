"""The duplicate guard: its window runs from the end of an attempt, per command."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from mcp import Client
from mcp.types import CallToolResult

from musectl.adapters.history_sqlite import SqliteHistory
from musectl.cli import Deps
from musectl.domain.history import RunOutcome, RunStart
from musectl.domain.media import Generated, MediaKind
from musectl.domain.problem import busy, generation_timeout
from musectl.mcp import spend_tools
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x10\x00\x00\x00\x09"
VOICE = {"text": "said once", "voice": "Helio"}


def _mp4(width: int, height: int) -> bytes:
    def box(kind: bytes, body: bytes) -> bytes:
        return (len(body) + 8).to_bytes(4, "big") + kind + body

    size = (width << 16).to_bytes(4, "big") + (height << 16).to_bytes(4, "big")
    return box(b"ftyp", b"isom") + box(
        b"moov", box(b"trak", box(b"tkhd", bytes(76) + size))
    )


def _call(server: Any, tool: str, arguments: dict[str, Any]) -> CallToolResult:
    async def go() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(go())


def _type(result: CallToolResult) -> str | None:
    if not result.is_error:
        return None
    assert result.structured_content
    return result.structured_content["error"]["type"].rsplit("#", 1)[-1]


@pytest.fixture
def stored(
    tmp_path: Path, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> tuple[Deps, Path]:
    home = tmp_path / "home"
    monkeypatch.setenv("MUSECTL_HOME", str(home))
    db = home / "history.db"
    return Deps(gateway, nullcontext, SqliteHistory(db, "store")), db


def _row(deps: Deps, db: Path, started_ago: float, finished_ago: float | None) -> None:
    """One ``voice tts`` row for VOICE, written by an earlier process."""
    run_id = deps.history.start(
        RunStart("voice tts", MediaKind.AUDIO, VOICE["text"], "mcp")
    )
    now = datetime.now(UTC)
    finished = None
    if finished_ago is not None:
        deps.history.finish(
            run_id,
            RunOutcome(
                "fail",
                "generation-timeout",
                "late",
                None,
                None,
                None,
                None,
                None,
                None,
                1.0,
                None,
                None,
            ),
        )
        finished = (now - timedelta(seconds=finished_ago)).isoformat()
    with sqlite3.connect(db) as connection:
        connection.execute(
            "UPDATE runs SET started_at=?, finished_at=? WHERE id=?",
            ((now - timedelta(seconds=started_ago)).isoformat(), finished, run_id),
        )
    connection.close()


def _server(root: Path, deps: Deps) -> Any:
    return build_server(McpSettings(root, False, 10), deps)


@pytest.mark.parametrize(
    ("started_ago", "finished_ago", "refused"),
    [
        (1300, 60, True),  # a long run that timed out a minute ago
        (1100, 1000, False),  # ended more than fifteen minutes ago
        (2000, None, True),  # no end recorded, inside deadline plus window
        (2200, None, False),  # no end recorded, past deadline plus window
    ],
)
def test_history_blocks_for_the_window_after_a_run_ends(
    tmp_path: Path,
    stored: tuple[Deps, Path],
    gateway: FakeGateway,
    started_ago: float,
    finished_ago: float | None,
    refused: bool,
) -> None:
    deps, db = stored
    _row(deps, db, started_ago, finished_ago)
    result = _call(_server(tmp_path / "root", deps), "musectl_voice_tts", VOICE)
    assert _type(result) == ("duplicate-prompt" if refused else None)
    assert len(gateway.turns) == (0 if refused else 1)


def test_memory_blocks_for_the_window_after_an_attempt_ends(
    tmp_path: Path, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [datetime(2026, 1, 1, tzinfo=UTC)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return now[0]

    monkeypatch.setattr(spend_tools, "datetime", Clock)
    window = spend_tools.DUPLICATE_WINDOW_S

    async def slow(turn: Any) -> Generated:
        gateway.turns.append(turn)
        await asyncio.sleep(0)
        now[0] += timedelta(seconds=window + 1)  # outlasts the window
        raise generation_timeout("late")

    gateway.generate = slow
    deps = Deps(gateway, nullcontext, MemoryHistory("off"))
    server = _server(tmp_path / "root", deps)
    assert _type(_call(server, "musectl_voice_tts", VOICE)) == "generation-timeout"
    now[0] += timedelta(seconds=window - 1)  # still inside the window after the end
    assert _type(_call(server, "musectl_voice_tts", VOICE)) == "duplicate-prompt"
    assert len(gateway.turns) == 1
    now[0] += timedelta(seconds=2)  # past the window after the end: sent again
    assert _type(_call(server, "musectl_voice_tts", VOICE)) == "generation-timeout"
    assert len(gateway.turns) == 2


def test_cancelling_the_request_cancels_the_generation() -> None:
    seen: list[str] = []

    async def held() -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            seen.append("cancelled")
            raise

    async def go() -> None:
        outer = asyncio.create_task(spend_tools._with_progress(held(), cast(Any, None)))
        await asyncio.sleep(0.01)
        outer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await outer
        await asyncio.sleep(0)

    asyncio.run(go())
    assert seen == ["cancelled"]


def test_a_refunded_repeat_keeps_the_earlier_attempt(
    tmp_path: Path, gateway: FakeGateway
) -> None:
    deps = Deps(gateway, nullcontext, MemoryHistory("off"))
    server = _server(tmp_path / "root", deps)
    entered, release = asyncio.Event(), asyncio.Event()

    async def generate(turn: Any) -> Generated:
        gateway.turns.append(turn)
        if len(gateway.turns) == 1:  # call A: in flight until released, then late
            entered.set()
            await asyncio.wait_for(release.wait(), 10)
            raise generation_timeout("late")
        raise busy("busy")  # call B: nothing sent

    gateway.generate = generate

    async def go() -> list[str | None]:
        async with Client(server) as client:
            a = asyncio.create_task(client.call_tool("musectl_voice_tts", VOICE))
            await asyncio.wait_for(entered.wait(), 10)
            b = await client.call_tool("musectl_voice_tts", {**VOICE, "repeat": True})
            release.set()
            c = await client.call_tool("musectl_voice_tts", VOICE)
            return [_type(await a), _type(b), _type(c)]

    assert asyncio.run(go()) == ["generation-timeout", "busy", "duplicate-prompt"]


def test_the_same_prompt_for_another_command_is_sent(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    server = _server(tmp_path / "root", deps)
    assert _type(_call(server, "musectl_voice_tts", VOICE)) is None
    gateway.media = PNG
    result = _call(server, "musectl_generate_image", {"prompt": VOICE["text"]})
    assert _type(result) is None
    assert len(gateway.turns) == 2


def test_the_same_command_and_prompt_with_other_refs_is_refused_unless_repeat(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    for name in ("a.png", "b.png"):
        (root / name).write_bytes(PNG)
    gateway.media = PNG
    server = _server(root, deps)
    tool = "musectl_generate_image"
    assert _type(_call(server, tool, {"prompt": "edit", "refs": ["a.png"]})) is None
    second = {"prompt": "edit", "refs": ["b.png"]}
    assert _type(_call(server, tool, second)) == "duplicate-prompt"
    assert _type(_call(server, tool, {**second, "repeat": True})) is None
    assert len(gateway.turns) == 2


@pytest.mark.parametrize(
    ("tool", "arguments", "media"),
    [
        ("musectl_voice_tts", VOICE, b"ID3fake-mp3"),
        ("musectl_generate_image", {"prompt": "kept"}, PNG),
        ("musectl_generate_image", {"prompt": "kept", "refs": ["a.png"]}, PNG),
        ("musectl_generate_video", {"prompt": "kept"}, _mp4(16, 9)),
        (
            "musectl_generate_video",
            {"prompt": "kept", "mode": "i2v", "refs": ["a.png"]},
            _mp4(16, 9),
        ),
        (
            "musectl_generate_video",
            {"prompt": "kept", "mode": "r2v", "refs": ["a.png"]},
            _mp4(16, 9),
        ),
    ],
)
def test_a_restarted_server_refuses_from_history_for_each_command(
    tmp_path: Path,
    stored: tuple[Deps, Path],
    gateway: FakeGateway,
    tool: str,
    arguments: dict[str, Any],
    media: bytes,
) -> None:
    deps, _ = stored
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.png").write_bytes(PNG)
    gateway.media = media
    assert _type(_call(_server(root, deps), tool, arguments)) is None
    assert _type(_call(_server(root, deps), tool, arguments)) == "duplicate-prompt"
    assert len(gateway.turns) == 1
