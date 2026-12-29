"""Spend tools validate every guard before calling the fake gateway."""

from __future__ import annotations

import asyncio
import os
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp.types import CallToolResult

from musectl.adapters.history_sqlite import SqliteHistory
from musectl.cli import Deps
from musectl.domain.conversation import ChatChoice, ConversationId
from musectl.domain.history import RunOutcome, RunStart
from musectl.domain.media import Generated, MediaKind
from musectl.domain.problem import (
    ProblemKind,
    ambiguous_result,
    not_found,
    submit_unconfirmed,
)
from musectl.domain.usage import Usage
from musectl.mcp.server import McpSettings, build_server
from musectl.mcp.spend_tools import ASK_THE_PERSON
from tests.cli.test_transport_refusal import Direct
from tests.cli.test_video import box
from tests.conftest import SAMPLE_MP3, SAMPLE_PNG, FakeGateway
from tests.memory_history import MemoryHistory

SPEND_NAMES = {"musectl_voice_tts", "musectl_generate_image", "musectl_generate_video"}


def _server(root: Path, deps: Deps, max_generations: int = 10) -> MCPServer:
    return build_server(McpSettings(root, False, max_generations), deps)


def _call(
    server: MCPServer, tool: str, arguments: dict[str, Any], **kwargs: Any
) -> CallToolResult:
    async def go() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(tool, arguments, **kwargs)

    return asyncio.run(go())


def _error(result: CallToolResult) -> dict[str, Any]:
    assert result.is_error
    assert result.structured_content
    return result.structured_content["error"]


def _mp4(width: int, height: int) -> bytes:
    def box(kind: bytes, body: bytes) -> bytes:
        return (len(body) + 8).to_bytes(4, "big") + kind + body

    size = (width << 16).to_bytes(4, "big") + (height << 16).to_bytes(4, "big")
    trak = box(b"trak", box(b"tkhd", bytes(76) + size))
    return box(b"ftyp", b"isom") + box(b"moov", trak)


def test_noise_video_uses_only_the_direct_engine(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gateway, "read_usage", pytest.fail)
    direct = Direct(_mp4(16, 9) + box(b"mdat", b"frame"))
    server = _server(tmp_path, replace(deps, generator=direct, transport="noise"))
    result = _call(
        server, "musectl_generate_video", {"prompt": "fox", "chat": "side-1"}
    )
    assert not result.is_error
    (turn,) = direct.turns
    assert turn.chat == ConversationId("side-1")
    assert gateway.turns == []


@pytest.mark.parametrize(
    "options", [{"cost": True}, {"chat": "new"}, {"mode": "i2v", "refs": ["frame.png"]}]
)
def test_noise_video_refuses_browser_options(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    monkeypatch: pytest.MonkeyPatch,
    options: dict[str, Any],
) -> None:
    monkeypatch.setattr(gateway, "read_usage", pytest.fail)
    (tmp_path / "frame.png").write_bytes(SAMPLE_PNG)
    direct = Direct(_mp4(16, 9))
    server = _server(tmp_path, replace(deps, generator=direct, transport="noise"))
    result = _call(server, "musectl_generate_video", {"prompt": "fox", **options})
    assert _error(result)["type"].endswith("#invalid-input")
    assert direct.turns == gateway.turns == []


@pytest.mark.parametrize(
    ("tool", "arguments", "media"),
    [
        ("musectl_voice_tts", {"text": "side chat", "voice": "Helio"}, SAMPLE_MP3),
        (
            "musectl_generate_image",
            {"prompt": "side chat"},
            SAMPLE_PNG,
        ),
        ("musectl_generate_video", {"prompt": "side chat"}, _mp4(16, 9)),
    ],
)
def test_each_tool_sends_to_the_chat_it_is_given(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    tool: str,
    arguments: dict[str, Any],
    media: bytes,
) -> None:
    gateway.media, gateway.chat = media, ConversationId("side-1")
    result = _call(_server(tmp_path, deps), tool, {**arguments, "chat": "new"})
    assert not result.is_error
    assert gateway.turns[0].chat is ChatChoice.NEW
    assert result.structured_content
    assert result.structured_content["chat"] == "side-1"


@pytest.mark.parametrize("out_file", ["../x.webp"])
def test_out_file_outside_root_refused(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, out_file: str
) -> None:
    result = _call(
        _server(tmp_path / "root", deps),
        "musectl_generate_image",
        {"prompt": "scene", "out_file": out_file},
    )
    assert _error(result)["type"].endswith("#invalid-input")
    assert gateway.turns == []


def test_out_file_absolute_outside_root_refused(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    result = _call(
        _server(tmp_path / "root", deps),
        "musectl_generate_image",
        {"prompt": "scene", "out_file": str(tmp_path / "x.webp")},
    )
    assert _error(result)["type"].endswith("#invalid-input")
    assert gateway.turns == []


@pytest.mark.parametrize(
    ("tool", "arguments", "media"),
    [
        ("musectl_voice_tts", {"text": "out file", "voice": "Helio"}, SAMPLE_MP3),
        (
            "musectl_generate_image",
            {"prompt": "out file"},
            SAMPLE_PNG,
        ),
        (
            "musectl_generate_video",
            {"prompt": "out file"},
            _mp4(16, 9),
        ),
    ],
)
def test_out_file_succeeds_for_each_tool(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    tool: str,
    arguments: dict[str, Any],
    media: bytes,
) -> None:
    gateway.media = media
    root = tmp_path / "root"
    root.mkdir()
    result = _call(_server(root, deps), tool, {**arguments, "out_file": "chosen"})
    assert not result.is_error
    assert len(gateway.turns) == 1


def test_out_file_symlink_outside_root_refused(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    link = root / "escape.webp"
    try:
        link.symlink_to(tmp_path / "outside.webp")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")
    result = _call(
        _server(root, deps),
        "musectl_generate_image",
        {"prompt": "scene", "out_file": str(link)},
    )
    assert _error(result)["type"].endswith("#invalid-input")
    assert gateway.turns == []


@pytest.mark.parametrize(
    "refs",
    [
        lambda tmp: [str(tmp / "outside.webp")],
    ],
)
def test_ref_outside_root_refused(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, refs: Any
) -> None:
    result = _call(
        _server(tmp_path / "root", deps),
        "musectl_generate_image",
        {"prompt": "scene", "refs": refs(tmp_path)},
    )
    assert _error(result)["type"].endswith("#invalid-input")
    assert gateway.turns == []


def test_ref_inside_home_refused(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Path(os.environ["MUSECTL_HOME"])
    monkeypatch.setenv("MUSECTL_HOME", str(home))
    root = tmp_path / "root"
    root.mkdir()
    secret = home / "secret.webp"
    secret.parent.mkdir(parents=True)
    secret.write_bytes(b"RIFFxxxxWEBP")
    # The home is protected even when its location is below the output root.
    monkeypatch.setenv("MUSECTL_HOME", str(root / ".musectl"))
    protected = root / ".musectl" / "secret.webp"
    protected.parent.mkdir()
    protected.write_bytes(b"RIFFxxxxWEBP")
    result = _call(
        _server(root, deps),
        "musectl_generate_image",
        {"prompt": "scene", "refs": [str(protected)]},
    )
    assert _error(result)["type"].endswith("#invalid-input")
    assert gateway.turns == []


def test_ref_not_an_image_refused(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    root = tmp_path / "root"
    root.mkdir()
    (root / "bad.webp").write_bytes(b"not an image")
    result = _call(
        _server(root, deps),
        "musectl_generate_image",
        {"prompt": "scene", "refs": ["bad.webp"]},
    )
    assert _error(result)["type"].endswith("#invalid-input")
    assert gateway.turns == []


def test_a_chat_that_did_not_open_does_not_block_the_corrected_retry(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    server = _server(tmp_path, deps)
    arguments = {"text": "retry me", "voice": "Helio"}
    gateway.error = not_found("chat typo did not open")
    failed = _call(server, "musectl_voice_tts", {**arguments, "chat": "typo"})
    assert _error(failed)["type"].endswith("#not-found")
    gateway.error = None
    assert not _call(
        server, "musectl_voice_tts", {**arguments, "chat": "side-0"}
    ).is_error


def test_duplicate_prompt_within_window_refused(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    row_id = deps.history.start(
        RunStart("image t2i", MediaKind.IMAGE, "same scene", "mcp")
    )
    memory = cast(MemoryHistory, deps.history)
    record = memory._records[0]
    memory._records[0] = replace(
        record, started_at=datetime.now(UTC) - timedelta(seconds=60)
    )
    result = _call(
        _server(tmp_path / "root", deps),
        "musectl_generate_image",
        {"prompt": "same scene"},
    )
    error = _error(result)
    assert error["type"].endswith("#duplicate-prompt")
    assert str(row_id) in error["detail"]
    assert "chat" in error["detail"]
    assert gateway.turns == []


def test_nothing_sent_failure_does_not_block_retry(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    run_id = deps.history.start(
        RunStart("voice tts", MediaKind.AUDIO, "retry me", "mcp")
    )
    deps.history.finish(
        run_id,
        RunOutcome(
            "fail", "busy", "busy", None, None, None, None, None, None, 0, None, None
        ),
    )
    result = _call(
        _server(tmp_path / "root", deps),
        "musectl_voice_tts",
        {"text": "retry me", "voice": "Helio"},
    )
    assert not result.is_error
    assert len(gateway.turns) == 1


def test_eleventh_spend_call_gets_spend_limit(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    server = _server(tmp_path / "root", deps, 10)
    for index in range(10):
        word = (
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
        )[index]
        result = _call(
            server, "musectl_voice_tts", {"text": f"unique {word}", "voice": "Helio"}
        )
        assert not result.is_error
    result = _call(
        server, "musectl_voice_tts", {"text": "unique eleven", "voice": "Helio"}
    )
    assert _error(result)["type"].endswith("#spend-limit")
    assert len(gateway.turns) == 10


@pytest.mark.parametrize("problem", [submit_unconfirmed, ambiguous_result])
def test_match_failure_keeps_spend_and_duplicate_reservations(
    tmp_path: Path, gateway: FakeGateway, problem: ProblemKind
) -> None:
    db = tmp_path / "history.db"

    def server() -> MCPServer:
        deps = Deps(gateway, nullcontext, SqliteHistory(db, "store"))
        return _server(tmp_path / "root", deps, 1)

    first = server()
    gateway.error = problem("no unique match")
    result = _call(first, "musectl_generate_image", {"prompt": "a lake"})
    error = _error(result)
    assert error["type"].endswith("#" + problem.slug)
    assert error["retryable"] is False
    assert SqliteHistory(db, "store").runs(1, True)[0].problem_type == problem.slug
    second = _call(first, "musectl_generate_image", {"prompt": "a mountain"})
    assert _error(second)["type"].endswith("#spend-limit")
    repeat = _call(server(), "musectl_generate_image", {"prompt": "a lake"})
    assert _error(repeat)["type"].endswith("#duplicate-prompt")
    assert len(gateway.turns) == 1


def test_nothing_sent_failure_refunds_spend_and_duplicate_reservation(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    from musectl.domain.problem import busy

    server = _server(tmp_path / "root", deps, 1)
    gateway.error = busy("busy")
    first = _call(server, "musectl_voice_tts", {"text": "retry", "voice": "Helio"})
    assert _error(first)["type"].endswith("#busy")
    gateway.error = None
    retry = _call(server, "musectl_voice_tts", {"text": "retry", "voice": "Helio"})
    assert not retry.is_error
    assert len(gateway.turns) == 2


def test_a_run_refused_for_a_used_up_quota_is_not_counted_as_sent(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    server = _server(tmp_path / "root", deps, 1)
    room = asyncio.run(gateway.read_usage())
    usage = replace(room, percent_used=100, quota_status="NONE")

    async def read_usage() -> Usage:
        return usage

    gateway.read_usage = read_usage
    call = {"text": "retry", "voice": "Helio", "cost": True}
    assert _error(_call(server, "musectl_voice_tts", call))["type"].endswith(
        "#quota-exhausted"
    )
    assert gateway.turns == []
    usage = room
    assert not _call(server, "musectl_voice_tts", call).is_error


def test_concurrent_duplicate_prompt_is_refused_without_spending_count(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    history_off = Deps(gateway, nullcontext, MemoryHistory("off"))
    server = _server(tmp_path / "root", history_off, 2)
    entered, release = asyncio.Event(), asyncio.Event()

    async def held_generate(turn: Any) -> Generated:
        gateway.turns.append(turn)
        entered.set()
        await asyncio.wait_for(release.wait(), 10)
        return Generated(gateway.media)

    gateway.generate = held_generate

    async def go() -> tuple[CallToolResult, CallToolResult, CallToolResult]:
        async with Client(server) as client:
            first = asyncio.create_task(
                client.call_tool(
                    "musectl_voice_tts", {"text": "same", "voice": "Helio"}
                )
            )
            await asyncio.wait_for(entered.wait(), 10)
            second = asyncio.create_task(
                client.call_tool(
                    "musectl_voice_tts", {"text": "same", "voice": "Helio"}
                )
            )
            await asyncio.sleep(0.05)
            release.set()
            first_result, second_result = await asyncio.gather(first, second)
            third = await client.call_tool(
                "musectl_voice_tts", {"text": "distinct", "voice": "Helio"}
            )
            return first_result, second_result, third

    first, second, third = asyncio.run(go())
    assert not first.is_error
    assert _error(second)["type"].endswith("#duplicate-prompt")
    assert not third.is_error
    assert len(gateway.turns) == 2


def test_history_off_guards_in_memory(
    tmp_path: Path, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("MUSECTL_HOME", str(home))
    deps = Deps(gateway, nullcontext, SqliteHistory(home / "history.db", "off"))
    server = _server(tmp_path / "root", deps)
    assert not _call(
        server, "musectl_voice_tts", {"text": "same", "voice": "Helio"}
    ).is_error
    result = _call(server, "musectl_voice_tts", {"text": "same", "voice": "Helio"})
    assert _error(result)["type"].endswith("#duplicate-prompt")
    assert not (home / "history.db").exists()
    assert len(gateway.turns) == 1


def test_no_spend_hides_spend_tools(tmp_path: Path, deps: Deps) -> None:
    server = build_server(McpSettings(tmp_path / "root", True), deps)

    async def go() -> set[str]:
        async with Client(server) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    assert not (SPEND_NAMES & asyncio.run(go()))


def test_repeat_true_sends_once(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    server = _server(tmp_path / "root", deps)
    result = _call(
        server,
        "musectl_voice_tts",
        {"text": "repeat once", "voice": "Helio", "repeat": True},
    )
    assert not result.is_error
    assert len(gateway.turns) == 1


def test_progress_reported_while_generating(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.mcp import spend_tools

    reports: list[Any] = []

    async def slow(turn: Any) -> Generated:
        await asyncio.sleep(0.12)
        gateway.turns.append(turn)
        return Generated(gateway.media)

    monkeypatch.setattr(gateway, "generate", slow)
    monkeypatch.setattr(spend_tools.SpendTools, "PROGRESS_EVERY_S", 0.05)

    async def progress_callback(
        progress: float, total: float | None, message: str | None
    ) -> None:
        reports.append((progress, total, message))

    async def go() -> CallToolResult:
        async with Client(_server(tmp_path / "root", deps)) as client:
            return await client.call_tool(
                "musectl_voice_tts",
                {"text": "slow", "voice": "Helio"},
                progress_callback=progress_callback,
                meta={"progressToken": "token"},
            )

    result = asyncio.run(go())
    assert not result.is_error
    assert reports


@pytest.mark.parametrize("present", [False, True])
@pytest.mark.parametrize("out_file", [".", "", "sub/..", "ROOT"])
def test_out_file_naming_the_root_is_refused(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, out_file: str, present: bool
) -> None:
    root = tmp_path / "root"
    if present:
        root.mkdir()
    value = str(root) if out_file == "ROOT" else out_file
    result = _call(
        _server(root, deps),
        "musectl_voice_tts",
        {"text": "beside the root", "voice": "Helio", "out_file": value},
    )
    assert _error(result)["type"].endswith("#invalid-input")
    assert gateway.turns == []
    assert list(tmp_path.iterdir()) == ([root] if present else [])


@pytest.mark.parametrize("argument", ["out_file", "out_dir", "refs"])
def test_unc_paths_are_refused_for_every_path_argument(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, argument: str
) -> None:
    value = "\\\\host\\share\\x.png"
    result = _call(
        _server(tmp_path / "root", deps),
        "musectl_generate_image",
        {"prompt": "remote", argument: [value] if argument == "refs" else value},
    )
    assert _error(result)["type"].endswith("#invalid-input")
    assert gateway.turns == []


def _progress_reports(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> tuple[CallToolResult, list[float]]:
    from musectl.mcp import spend_tools

    reports: list[float] = []

    async def slow(turn: Any) -> Generated:
        await asyncio.sleep(0.25)
        gateway.turns.append(turn)
        return Generated(gateway.media)

    monkeypatch.setattr(gateway, "generate", slow)
    monkeypatch.setattr(spend_tools.SpendTools, "PROGRESS_EVERY_S", 0.05)

    async def progress_callback(
        progress: float, total: float | None, message: str | None
    ) -> None:
        reports.append(progress)

    async def go() -> CallToolResult:
        async with Client(_server(tmp_path / "root", deps)) as client:
            return await client.call_tool(
                "musectl_voice_tts",
                {"text": "slow", "voice": "Helio"},
                progress_callback=progress_callback,
                meta={"progressToken": "token"},
            )

    return asyncio.run(go()), reports


def test_progress_reports_strictly_increasing_elapsed_seconds(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, reports = _progress_reports(tmp_path, deps, gateway, monkeypatch)
    assert not result.is_error
    assert len(reports) >= 2
    assert reports[0] > 0
    assert reports == sorted(set(reports))


def test_a_failing_progress_report_does_not_cancel_the_generation(
    tmp_path: Path, deps: Deps, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mcp.server.mcpserver.context import Context

    async def failing(*_: Any, **__: Any) -> None:
        raise RuntimeError("the client went away")

    monkeypatch.setattr(Context, "report_progress", failing)
    result, _ = _progress_reports(tmp_path, deps, gateway, monkeypatch)
    assert not result.is_error
    assert len(gateway.turns) == 1


@pytest.mark.parametrize(
    ("tool", "arguments", "detail"),
    [
        ("musectl_generate_video", {"mode": "x2v"}, "mode must be t2v, i2v, or r2v"),
        ("musectl_generate_video", {"mode": "i2v"}, "refs do not match"),
        ("musectl_generate_video", {"mode": "r2v"}, "refs do not match"),
        (
            "musectl_voice_tts",
            {"voice": "Ava", "speakers": ["Ava:Ben"]},
            "give voice or speakers, not both",
        ),
    ],
)
def test_arguments_that_cannot_succeed_are_refused_before_sending(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    tool: str,
    arguments: dict[str, Any],
    detail: str,
) -> None:
    prompt = {"text" if tool == "musectl_voice_tts" else "prompt": "scene"}
    result = _call(_server(tmp_path / "root", deps), tool, prompt | arguments)
    error = _error(result)
    assert error["type"].endswith("#invalid-input")
    assert detail in error["detail"]
    assert gateway.turns == []


def test_mcp_spend_limit_keeps_its_title_and_sends_the_agent_to_the_person(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    server = _server(tmp_path / "root", deps, 1)
    first = _call(server, "musectl_voice_tts", {"text": "first", "voice": "Helio"})
    assert not first.is_error
    second = _call(server, "musectl_voice_tts", {"text": "second", "voice": "Helio"})
    assert _error(second) == {
        "type": "https://github.com/ffroliva/musectl/blob/main/docs/problems.md#spend-limit",
        "title": "MCP generation limit reached",
        "status": 429,
        "detail": "this server has reached its generation limit",
        "retryable": False,
        "remediation": ASK_THE_PERSON,
        "exit_code": 2,
        "docs": "musectl docs spend-limit",
    }


def test_the_speech_tool_uses_a_custom_voice(
    tmp_path: Path, deps: Deps, gateway: FakeGateway
) -> None:
    from musectl.adapters.voice_store import JsonCustomVoiceStore
    from musectl.domain.custom_voice import CustomVoice

    store = JsonCustomVoiceStore(tmp_path / "custom-voices.json")
    store.save((CustomVoice("Marcus", "Helio", 70),))
    server = _server(tmp_path, replace(deps, custom_voices=lambda: store))
    sent = _call(server, "musectl_voice_tts", {"text": "Hello.", "voice": "marcus"})
    assert not sent.is_error
    assert '--voice "Helio" --speed 70 ' in gateway.turns[0].prompt

    store.path.write_text("{", encoding="utf-8")
    refused = _call(server, "musectl_voice_tts", {"text": "Bye.", "voice": "Helio"})
    assert "custom-voices.json" in _error(refused)["detail"]
    assert len(gateway.turns) == 1
