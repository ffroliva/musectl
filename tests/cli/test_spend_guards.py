"""CLI spend guards: duplicate guard (--repeat), spend cap and no-spend mode."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from musectl.cli import Deps, run
from musectl.domain.history import RunOutcome, RunStart
from musectl.domain.media import MediaKind
from musectl.domain.problem import generation_timeout
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x10\x00\x00\x00\x09"


def _mp4(width: int, height: int) -> bytes:
    def box(kind: bytes, body: bytes) -> bytes:
        return (len(body) + 8).to_bytes(4, "big") + kind + body

    size = (width << 16).to_bytes(4, "big") + (height << 16).to_bytes(4, "big")
    trak = box(b"trak", box(b"tkhd", bytes(76) + size))
    return box(b"ftyp", b"isom") + box(b"moov", trak)


@pytest.mark.parametrize(
    ("command", "argv_fn", "media"),
    [
        (
            "voice tts",
            lambda _r: ["voice", "tts", "Hello.", "--voice", "Helio"],
            b"ID3fake-mp3",
        ),
        ("image t2i", lambda _r: ["image", "t2i", "a fox"], PNG),
        ("image i2i", lambda r: ["image", "i2i", "a fox", "--ref", str(r)], PNG),
        ("video t2v", lambda _r: ["video", "t2v", "a fox"], _mp4(16, 9)),
        ("video i2v", lambda r: ["video", "i2v", str(r), "a fox"], _mp4(16, 9)),
        (
            "video r2v",
            lambda r: ["video", "r2v", "a fox", "--ref", str(r)],
            _mp4(16, 9),
        ),
    ],
)
def test_every_generation_command_guards_duplicates_and_accepts_repeat(
    tmp_path: Path,
    gateway: FakeGateway,
    capsys: pytest.CaptureFixture[str],
    command: str,
    argv_fn,
    media: bytes,
) -> None:
    ref = tmp_path / "ref.png"
    ref.write_bytes(PNG)
    gateway.media = media
    deps = Deps(gateway, lambda: _null_lock(), MemoryHistory("redacted"))
    argv = [*argv_fn(ref), "--out-dir", str(tmp_path), "--json"]

    # A succeeded run is NOT refused on the command line (asking for another take).
    assert run(argv, deps) == 0
    capsys.readouterr()
    assert run(argv, deps) == 0
    capsys.readouterr()
    assert len(gateway.turns) == 2

    # Next run times out (uncertain outcome, stored with prompt hash only in redacted mode).
    gateway.error = generation_timeout("late")
    assert run(argv, deps) == 44
    capsys.readouterr()

    # Running the same command again is refused before sending.
    gateway.error = None
    assert run(argv, deps) == 2
    err = json.loads(capsys.readouterr().out)["error"]
    assert err["type"].endswith("#duplicate-prompt")
    assert "musectl history show 3" in err["detail"]
    assert len(gateway.turns) == 3

    # Passing --repeat sends it explicitly.
    assert run([*argv, "--repeat"], deps) == 0
    capsys.readouterr()
    assert len(gateway.turns) == 4


def _null_lock():
    from contextlib import nullcontext

    return nullcontext()


@pytest.mark.parametrize("value", ["true", "TRUE", "1", "yes", "Yes"])
def test_no_spend_refuses_generation_before_gateway_and_allows_reads(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    value: str,
) -> None:
    monkeypatch.setenv("MUSECTL_NO_SPEND", value)
    argv = ["image", "t2i", "a fox", "--out-dir", str(tmp_path), "--json"]
    assert run(argv, deps) == 2
    err = json.loads(capsys.readouterr().out)["error"]
    assert err["type"].endswith("#spend-limit")
    assert "MUSECTL_NO_SPEND" in err["detail"]
    assert gateway.turns == []
    # Read-only commands keep working.
    assert run(["history", "list", "--json"], deps) == 0
    capsys.readouterr()


@pytest.mark.parametrize("value", ["false", "0", "no", "NO"])
def test_no_spend_false_values_allow_generation(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    gateway.media = PNG
    monkeypatch.setenv("MUSECTL_NO_SPEND", value)
    assert run(["image", "t2i", "a fox", "--out-dir", str(tmp_path)], deps) == 0
    assert len(gateway.turns) == 1


@pytest.mark.parametrize(
    ("var", "value"),
    [
        ("MUSECTL_NO_SPEND", "maybe"),
        ("MUSECTL_MAX_GENERATIONS", "0"),
        ("MUSECTL_MAX_GENERATIONS", "-2"),
        ("MUSECTL_MAX_GENERATIONS", "abc"),
    ],
)
def test_invalid_guard_setting_is_refused_not_ignored(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    var: str,
    value: str,
) -> None:
    monkeypatch.setenv(var, value)
    assert (
        run(["image", "t2i", "a fox", "--out-dir", str(tmp_path), "--json"], deps) == 2
    )
    err = json.loads(capsys.readouterr().out)["error"]
    assert err["type"].endswith("#invalid-input")
    assert var in err["detail"]
    assert gateway.turns == []


def test_max_generations_from_config_refuses_at_cap_and_with_history_off(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gateway.media = PNG
    monkeypatch.chdir(tmp_path)
    assert run(["config", "set", "MUSECTL_MAX_GENERATIONS", "1"], deps) == 0
    capsys.readouterr()

    assert run(["image", "t2i", "first", "--out-dir", str(tmp_path)], deps) == 0
    capsys.readouterr()
    assert (
        run(["image", "t2i", "second", "--out-dir", str(tmp_path), "--json"], deps) == 2
    )
    err = json.loads(capsys.readouterr().out)["error"]
    assert err["type"].endswith("#spend-limit")
    assert len(gateway.turns) == 1

    # With MUSECTL_HISTORY=off and cap set, refuse clearly before sending.
    off_deps = Deps(deps.gateway, deps.lock, MemoryHistory("off"))
    assert (
        run(["image", "t2i", "third", "--out-dir", str(tmp_path), "--json"], off_deps)
        == 2
    )
    err = json.loads(capsys.readouterr().out)["error"]
    assert err["type"].endswith("#invalid-input")
    assert "MUSECTL_HISTORY" in err["detail"]
    assert len(gateway.turns) == 1


def test_mcp_is_not_guarded_twice_by_cli_settings(
    tmp_path: Path,
    deps: Deps,
    gateway: FakeGateway,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from mcp import Client

    from musectl.mcp.server import McpSettings, build_server

    monkeypatch.setenv("MUSECTL_NO_SPEND", "true")
    monkeypatch.setenv("MUSECTL_MAX_GENERATIONS", "1")
    # Seed a prior run so CLI cap=1 would block, and NO_SPEND would block.
    run_id = deps.history.start(RunStart("image t2i", MediaKind.IMAGE, "seed", "cli"))
    deps.history.finish(
        run_id,
        RunOutcome("ok", None, None, "a.png", "png", 1, 1, 1, None, 1.0, None, None),
    )

    server = build_server(McpSettings(tmp_path / "root", False, 10), deps)

    async def go():
        async with Client(server) as client:
            return await client.call_tool(
                "musectl_voice_tts", {"text": "fresh", "voice": "Helio"}
            )

    result = asyncio.run(go())
    assert not result.is_error
    assert len(gateway.turns) == 1


def test_promptless_video_i2v_distinguishes_images_and_old_rows_still_block(
    tmp_path: Path,
    gateway: FakeGateway,
    capsys: pytest.CaptureFixture[str],
) -> None:
    img_a = tmp_path / "a.png"
    img_b = tmp_path / "b.png"
    img_a.write_bytes(PNG + b"aaaa")
    img_b.write_bytes(PNG + b"bbbb")
    gateway.media = _mp4(16, 9)
    history = MemoryHistory()
    deps = Deps(gateway, lambda: _null_lock(), history)

    # Uncertain run for a.png without a prompt.
    gateway.error = generation_timeout("late")
    assert run(["video", "i2v", str(img_a), "--out-dir", str(tmp_path)], deps) == 44
    capsys.readouterr()

    # Same image without a prompt is still refused.
    gateway.error = None
    assert (
        run(["video", "i2v", str(img_a), "--out-dir", str(tmp_path), "--json"], deps)
        == 2
    )
    err = json.loads(capsys.readouterr().out)["error"]
    assert err["type"].endswith("#duplicate-prompt")

    # Different image without a prompt is allowed.
    assert run(["video", "i2v", str(img_b), "--out-dir", str(tmp_path)], deps) == 0
    capsys.readouterr()
    assert len(gateway.turns) == 2

    # An old uncertain row without reference hashes still blocks.
    from dataclasses import replace

    history.clear()
    old_id = history.start(RunStart("video i2v", MediaKind.VIDEO, "", "cli"))
    history.finish(
        old_id,
        RunOutcome(
            "fail",
            "generation-timeout",
            None,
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
    history._records[-1] = replace(history._records[-1], references=None)
    assert (
        run(["video", "i2v", str(img_b), "--out-dir", str(tmp_path), "--json"], deps)
        == 2
    )
    err = json.loads(capsys.readouterr().out)["error"]
    assert err["type"].endswith("#duplicate-prompt")
    assert len(gateway.turns) == 2
