import argparse
import asyncio
import io
import json
import os
import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from musectl.cli import _fail_run, run
from musectl.domain.conversation import ConversationId
from musectl.domain.generation_record import generation_record
from musectl.domain.history import RunOutcome, RunStart, completed
from musectl.domain.media import MediaKind, Turn
from musectl.domain.problem import (
    PROBLEM_BASE,
    capture_failed,
    generation_timeout,
    no_media,
    output_mismatch,
)
from tests.memory_history import MemoryHistory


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


_CHAT = "musectl --transport noise chat"
_VIDEO = ["video", "t2v", "a fox"]


def _assert_recovery(err: str, command: str | None) -> dict:
    problem, *extra = err.splitlines()
    assert "chat media" not in problem
    assert "chat list" not in problem
    body = json.loads(problem)
    assert body["type"] == PROBLEM_BASE + capture_failed.slug
    if command is None:
        assert not extra
        return body
    (hint,) = extra
    assert f"`{_CHAT} {command}`" in hint
    assert hint.count("musectl ") == 1
    for term in (
        "manual",
        "noise",
        "consent",
        "cache",
        "--env-file",
        "--profile",
        "not run automatically",
    ):
        assert term in hint.lower()
    if command == "list":
        for term in (
            "chat media",
            "--type",
            "side-1",
            "http://",
            "https://",
            "workspace/",
        ):
            assert term not in hint
    return body


@pytest.mark.parametrize(
    ("command", "options", "kind"),
    [
        ("voice tts Hello. --voice Helio", "", "audio"),
        ("image t2i fox", "", "image"),
        ("image i2i warmer --ref frame.png", "--transport browser", "image"),
        ("video t2v fox", "", "video"),
        ("video i2v frame.png", "--transport browser", "video"),
        ("video r2v fox --ref frame.png", "env-browser", "video"),
        ("video t2v fox", "--transport auto", "video"),
        ("video t2v fox", "redacted", "video"),
        ("video t2v fox --chat side-1", "--transport browser", "list"),
        ("video t2v fox --chat new", "--transport browser", "list"),
        ("video t2v fox", "--transport noise", None),
        ("voice tts Hello. --voice Helio", "env-noise", None),
        ("video t2v fox --json", "--transport browser", None),
        ("video t2v fox", "nonterminal", None),
    ],
)
def test_interactive_recovery_hint(
    deps, gateway, frame, capsys, monkeypatch, command, options, kind
) -> None:
    from tests.cli.test_transport_refusal import Direct

    monkeypatch.setenv("MUSECTL_TELEMETRY", "0")
    monkeypatch.setattr(sys.stderr, "isatty", lambda: options != "nonterminal")
    if options.startswith("env-"):
        monkeypatch.setenv("MUSECTL_TRANSPORT", options.removeprefix("env-"))
    else:
        monkeypatch.delenv("MUSECTL_TRANSPORT", raising=False)
    if options == "redacted":
        deps = replace(deps, history=MemoryHistory("redacted"))
        options = "--transport browser"
    flags = options.split() if options.startswith("--") else []
    direct = Direct(
        capture_failed("fetch it with: musectl files get workspace/clip.mp4")
    )
    gateway.error = capture_failed("card did not load")
    assert run([*flags, *command.split()], replace(deps, generator=direct)) == 43
    assert len(gateway.turns) + len(direct.turns) == 1
    out, err = capsys.readouterr()
    if "--json" in command:
        assert not err
        assert json.loads(out)["error"]["type"].endswith("#capture-failed")
        assert "chat media" not in out
        assert "chat list" not in out
        return
    assert not out
    expected = f"media --list --type {kind}" if kind and kind != "list" else kind
    problem = _assert_recovery(err, expected)
    if "noise" in options:
        assert not gateway.turns
        assert "musectl files get workspace/clip.mp4" in problem["detail"]


def test_recovery_names_options_without_disclosing_their_values(
    deps, gateway, tmp_path, capsys, monkeypatch
):
    from musectl.adapters.profiles import profile_dir

    profile = "private-profile"
    profile_dir(Path(os.environ["MUSECTL_HOME"]), profile).mkdir(parents=True)
    env = tmp_path / "private-settings.env"
    env.write_text("MUSECTL_HISTORY=redacted\n", encoding="utf-8")
    monkeypatch.setenv("MUSECTL_TELEMETRY", "0")
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    gateway.error = capture_failed("card did not load")
    assert run(["--env-file", str(env), "--profile", profile, *_VIDEO], deps) == 43
    _, hint = capsys.readouterr().err.splitlines()
    assert "--profile" in hint
    assert "--env-file" in hint
    assert profile not in hint
    assert env.name not in hint
    assert str(tmp_path) not in hint
    assert len(gateway.turns) == 1


@pytest.fixture
def failed_video():
    error = capture_failed("card did not load")
    start = RunStart("video t2v", MediaKind.VIDEO, "a fox", "cli")
    outcome = RunOutcome(
        "fail",
        capture_failed.slug,
        error.problem.detail,
        None,
        None,
        None,
        None,
        None,
        None,
        0.1,
        None,
        None,
    )
    error.run = completed(1, start, outcome)
    return error


@pytest.mark.parametrize(
    ("chat", "conversation", "has_run", "target"),
    [
        (None, "side-1", True, "main"),
        ("side-1", None, True, "main"),
        ("side-1", None, False, "main"),
        (None, None, False, "main"),
        (None, None, True, None),
    ],
)
@pytest.mark.parametrize("mode", ["terminal", "nonterminal", "json"])
def test_recovery_hint_contradictory_and_missing_target_metadata(
    failed_video, capsys, monkeypatch, chat, conversation, has_run, target, mode
):
    monkeypatch.setattr(sys.stderr, "isatty", lambda: mode == "terminal")
    args = argparse.Namespace(_command_path="video t2v", _resolved_transport="browser")
    if target is not None:
        args.chat = target
    error = failed_video
    error.chat = ConversationId(chat) if chat else None
    error.run = replace(error.run, conversation=conversation) if has_run else None
    assert _fail_run(args, _VIDEO, error.problem, mode == "json", 0, ended=error) == 43
    out, err = capsys.readouterr()
    if mode == "json":
        assert not err
        assert "chat list" not in out
        assert "chat media" not in out
    else:
        assert not out
        _assert_recovery(err, "list" if mode == "terminal" else None)


def test_recovery_hint_absent_for_mcp_contradictory_metadata(deps, gateway, tmp_path):
    from tests.mcp.test_spend_tools import _call, _error, _server

    gateway.error = capture_failed("card did not load")
    gateway.error.chat = ConversationId("side-1")
    server = _server(tmp_path, deps)
    result = _call(
        server, "musectl_generate_video", {"prompt": "a fox", "chat": "main"}
    )
    assert _error(result)["type"].endswith("#capture-failed")
    text = "".join(getattr(block, "text", "") for block in result.content)
    assert "capture-failed" in text
    for term in ("chat list", "chat media", "Manual recovery"):
        assert term not in text
        assert term not in json.dumps(result.structured_content)


@pytest.mark.parametrize(
    ("transport", "command", "problem"),
    [
        (None, "video t2v", capture_failed),
        ("unknown", "video t2v", capture_failed),
        ("browser", "chat media", capture_failed),
        ("browser", "files get", capture_failed),
        ("browser", "video t2v", generation_timeout),
        ("browser", "video t2v", no_media),
        ("browser", "video t2v", output_mismatch),
    ],
)
def test_recovery_hint_absent_for_ineligible_failures(
    failed_video, capsys, monkeypatch, transport, command, problem
):
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    args = argparse.Namespace(_command_path=command, chat="main")
    if transport:
        args._resolved_transport = transport
    error = problem("failure detail")
    error.run = failed_video.run
    code = _fail_run(args, command.split(), error.problem, False, 0, ended=error)
    assert code == error.problem.exit_code
    assert json.loads(capsys.readouterr().err) == error.problem.to_dict()


@pytest.mark.parametrize("fail_stage", ["isatty", "write"])
def test_recovery_hint_output_failure_never_masks_exit_or_replays(
    deps, gateway, monkeypatch, fail_stage
):
    class BrokenTerminal(io.StringIO):
        def isatty(self):
            if fail_stage == "isatty":
                raise OSError("broken terminal")
            return True

        def write(self, data):
            if fail_stage == "write" and self.getvalue().endswith("\n"):
                raise BrokenPipeError("broken pipe")
            return super().write(data)

    monkeypatch.setenv("MUSECTL_TELEMETRY", "0")
    stream = BrokenTerminal()
    monkeypatch.setattr(sys, "stderr", stream)
    gateway.error = capture_failed("card did not load")
    assert run(_VIDEO, deps) == 43
    assert len(gateway.turns) == 1
    assert json.loads(stream.getvalue())["type"].endswith("#capture-failed")


def test_recovery_hint_leaves_history_and_telemetry_untouched(
    deps, gateway, capsys, monkeypatch
):
    from musectl.adapters.telemetry_sqlite import SqliteTelemetry

    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    gateway.error = capture_failed("card did not load")
    assert run(_VIDEO, deps) == 43
    problem, hint, *_ = capsys.readouterr().err.splitlines()
    assert f"{_CHAT} media --list --type video" in hint
    assert "chat media" not in problem
    record = deps.history.get(1)
    assert record is not None
    assert record.detail == "card did not load"
    assert record.problem_type == "capture-failed"
    weeks = SqliteTelemetry(Path(os.environ["MUSECTL_HOME"])).counters(4)
    week = next(iter(weeks.values()))
    assert week["command"] == {"video t2v": 1}
    assert week["exit"] == {"43:capture-failed": 1}
    assert "chat media" not in json.dumps(week)
