import asyncio
import json
import re
from pathlib import Path

import pytest

from musectl.cli import run
from musectl.domain.generation_record import generation_record
from musectl.domain.media import MediaKind, Turn


def test_make_video_returns_handler_result(deps, tmp_path) -> None:
    from musectl.cli.video import make_video

    result = asyncio.run(
        make_video(
            "t2v",
            "fox",
            refs=(),
            aspect=None,
            out_file=None,
            out_dir=tmp_path,
            cost=False,
            source="mcp",
            deps=deps,
        )
    )
    assert result.data["status"] == "ok"
    assert deps.history.runs(10, False)[0].source == "mcp"


def test_make_video_refuses_i2v_aspect_invalid_command_and_both_destinations(
    deps, tmp_path
):
    from musectl.cli.video import make_video
    from musectl.domain.problem import MuseProblem

    bad_inputs = [
        ("i2v", "fox", "9:16", None, tmp_path),
        ("zzz", "fox", None, None, tmp_path),
        ("t2v", "fox", None, tmp_path / "x.mp4", tmp_path),
    ]
    for command, prompt, aspect, out_file, out_dir in bad_inputs:
        coro = make_video(
            command,
            prompt,
            refs=(),
            aspect=aspect,
            out_file=out_file,
            out_dir=out_dir,
            cost=False,
            source="mcp",
            deps=deps,
        )
        with pytest.raises(MuseProblem):
            asyncio.run(coro)
    assert deps.gateway.turns == []


def box(kind: bytes, body: bytes) -> bytes:
    return (len(body) + 8).to_bytes(4, "big") + kind + body


def mp4(width: int, height: int) -> bytes:
    """A 5.5 second movie of one video track."""
    mvhd = bytes(12) + (1000).to_bytes(4, "big") + (5500).to_bytes(4, "big")
    size = (width << 16).to_bytes(4, "big") + (height << 16).to_bytes(4, "big")
    trak = box(b"trak", box(b"tkhd", bytes(76) + size))
    return box(b"ftyp", b"isom") + box(b"moov", box(b"mvhd", mvhd) + trak)


@pytest.fixture
def frame(tmp_path: Path) -> Path:
    path = tmp_path / "frame.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n")
    return path


@pytest.fixture(autouse=True)
def _video(gateway, monkeypatch, tmp_path) -> None:
    gateway.media = mp4(720, 1280)
    monkeypatch.chdir(tmp_path)


def test_t2v_saves_the_video_and_reports_it(deps, gateway, capsys, tmp_path) -> None:
    out = tmp_path / "clips"
    argv = ["video", "t2v", "a fox", "--aspect", "9:16", "--out-dir", str(out)]
    assert run([*argv, "--json"], deps) == 0

    data = json.loads(capsys.readouterr().out)
    path = Path(data.pop("path"))
    assert path.parent == out
    assert re.fullmatch(r"muse-t2v-[0-9a-f]{8}\.mp4", path.name)
    assert data.pop("record") == generation_record(deps.history.get(1))
    assert data.pop("elapsed_seconds") >= 0
    assert data == {
        "status": "ok",
        "bytes": len(gateway.media),
        "format": "mp4",
        "width": 720,
        "height": 1280,
        "duration_seconds": 5.5,
        "chat": "main",
    }
    prompt = "Generate a video, aspect ratio 9:16: a fox"
    assert gateway.turns == [Turn(prompt, MediaKind.VIDEO, 1200.0)]
    assert deps.history.runs(10, False)[0].source == "cli"


def test_video_cost_json_reports_usage_percentages(deps, capsys, tmp_path) -> None:
    argv = ["video", "t2v", "fox", "--json", "--cost"]
    assert run(argv, deps) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["usage_before_percent"] == result["usage_after_percent"] == 1


def test_a_video_over_two_percent_off_the_aspect_is_saved_then_refused(
    deps, gateway, capsys, tmp_path
) -> None:
    gateway.media = mp4(919, 1600)
    assert run(["video", "t2v", "x", "--aspect", "9:16"], deps) == 43
    err = capsys.readouterr().err
    assert "output-mismatch" in err
    assert "919x1600" in err
    assert len(gateway.turns) == 1
    assert len(list(tmp_path.glob("muse-t2v-*.mp4"))) == 1


ANIMATE = "Animate the attached image into a video, using it as the first frame"


@pytest.mark.parametrize(
    ("argv", "prompt"),
    [
        (["FRAME"], ANIMATE),
        (["FRAME", "it blinks"], f"{ANIMATE}: it blinks"),
        (["--initial-frame", "FRAME"], ANIMATE),
        (["it blinks", "--initial-frame", "FRAME"], f"{ANIMATE}: it blinks"),
    ],
)
def test_i2v_takes_the_image_as_positional_or_flag(
    argv, prompt, deps, gateway, frame, tmp_path
) -> None:
    argv = [str(frame) if part == "FRAME" else part for part in argv]
    assert run(["video", "i2v", *argv], deps) == 0
    assert gateway.turns[0].files == (frame,)
    assert gateway.turns[0].prompt == prompt
    assert len(list(tmp_path.glob("muse-i2v-*.mp4"))) == 1


def test_r2v_sends_the_references(deps, gateway, capsys, frame, tmp_path) -> None:
    target = tmp_path / "dance.MP4"
    argv = ["video", "r2v", "they dance", "--ref", str(frame), "--ref", str(frame)]
    assert run([*argv, "--out-file", str(target)], deps) == 0
    assert capsys.readouterr().out == f"{target}\n"
    assert gateway.turns[0].files == (frame, frame)
    assert gateway.turns[0].prompt == (
        "Generate a video, using the attached images as references "
        "(not as the first frame): they dance"
    )
    assert run([*argv, "--aspect", "9:16"], deps) == 0
    assert len(list(tmp_path.glob("muse-r2v-*.mp4"))) == 1


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["i2v"], "exactly one image file"),
        (["i2v", "FRAME", "p", "--initial-frame", "FRAME"], "not both"),
        (["t2v", "x", "--out-file", "a.webm"], ".mp4"),
        (["t2v", ""], "prompt is empty"),
    ],
)
def test_invalid_input_sends_nothing(
    argv, message, deps, gateway, capsys, frame
) -> None:
    argv = [str(frame) if part == "FRAME" else part for part in argv]
    assert run(["video", *argv], deps) == 2
    assert message in capsys.readouterr().err
    assert gateway.turns == []


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        ([], "required: video_command"),
        (["i2v", "frame.png", "--aspect", "9:16"], "unrecognized arguments: --aspect"),
        (
            ["i2v", "frame.png", "--end-frame", "frame.png"],
            "unrecognized arguments: --end-frame",
        ),
        (["t2v", "x", "--aspect", "1:1"], "invalid choice: '1:1'"),
        (["t2v", "x", "--duration", "5"], "unrecognized arguments: --duration"),
        (["r2v", "x"], "required: --ref"),
    ],
)
def test_a_wrong_video_command_line_exits_2(
    argv, message, deps, gateway, capsys
) -> None:
    with pytest.raises(SystemExit) as exc:
        run(["video", *argv], deps)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err
    assert gateway.turns == []


def test_i2v_refuses_an_image_path_as_the_prompt_of_initial_frame(
    deps, gateway, capsys, frame
) -> None:
    argv = ["video", "i2v", str(frame), "--initial-frame", str(frame)]
    assert run(argv, deps) == 2
    assert "not both" in capsys.readouterr().err
    assert gateway.turns == []


@pytest.mark.parametrize("prompt", ["notes.txt", "it blinks. " * 40])
def test_i2v_keeps_a_prompt_that_is_no_image(prompt, deps, gateway, frame) -> None:
    Path("notes.txt").write_text("not an image", encoding="utf-8")
    assert run(["video", "i2v", prompt, "--initial-frame", str(frame)], deps) == 0
    assert gateway.turns[0].prompt == f"{ANIMATE}: {prompt}"
