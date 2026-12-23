import asyncio
import json
import re
from pathlib import Path
from typing import Literal, cast

import pytest

from musectl.cli import run
from musectl.domain.generation_record import generation_record
from musectl.domain.media import MediaKind, Turn

PNG_REF = b"\x89PNG\r\n\x1a\n"


def test_make_image_returns_handler_result(deps, tmp_path) -> None:
    from musectl.cli.image import make_image

    deps.gateway.media = webp(1, 1)
    result = asyncio.run(
        make_image(
            "t2i",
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


def test_make_image_refuses_invalid_command_and_both_destinations(
    deps, tmp_path
) -> None:
    from musectl.cli.image import make_image
    from musectl.domain.problem import MuseProblem

    for command, out_file, out_dir in (
        ("t2v", None, tmp_path),
        ("t2i", tmp_path / "x.webp", tmp_path),
    ):
        coro = make_image(
            cast(Literal["t2i", "i2i"], command),
            "fox",
            refs=(),
            aspect=None,
            out_file=out_file,
            out_dir=out_dir,
            cost=False,
            source="mcp",
            deps=deps,
        )
        with pytest.raises(MuseProblem):
            asyncio.run(coro)
    assert deps.gateway.turns == []


def webp(width: int, height: int) -> bytes:
    canvas = (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    return b"RIFF\x16\0\0\0WEBPVP8X\x0a\0\0\0" + bytes(4) + canvas


@pytest.fixture
def ref(tmp_path: Path) -> Path:
    path = tmp_path / "ref.png"
    path.write_bytes(PNG_REF)
    return path


def test_t2i_saves_the_image_and_reports_it(deps, gateway, capsys, tmp_path) -> None:
    gateway.media = webp(1344, 768)
    argv = ["image", "t2i", "a fox", "--aspect", "16:9", "--out", str(tmp_path)]
    assert run([*argv, "--json"], deps) == 0

    data = json.loads(capsys.readouterr().out)
    path = Path(data.pop("path"))
    assert path.parent == tmp_path
    assert re.fullmatch(r"muse-t2i-[0-9a-f]{8}\.webp", path.name)
    assert path.read_bytes() == gateway.media
    assert data.pop("record") == generation_record(deps.history.get(1))
    assert data.pop("elapsed_seconds") >= 0
    assert data == {
        "status": "ok",
        "bytes": len(gateway.media),
        "format": "webp",
        "width": 1344,
        "height": 768,
        "duration_seconds": None,
        "chat": "main",
    }
    prompt = "Generate an image, aspect ratio 16:9: a fox"
    assert gateway.turns == [Turn(prompt, MediaKind.IMAGE, 600.0)]
    assert deps.history.runs(10, False)[0].source == "cli"


def test_image_cost_json_reports_usage_percentages(
    deps, gateway, capsys, tmp_path
) -> None:
    gateway.media = webp(1, 1)
    argv = ["image", "t2i", "fox", "--out-dir", str(tmp_path), "--json", "--cost"]
    assert run(argv, deps) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["usage_before_percent"] == result["usage_after_percent"] == 1


def test_image_takes_out_dir_and_out(deps) -> None:
    from musectl.cli import build_parser

    parser = build_parser()
    for option in ("--out-dir", "--out"):
        args = parser.parse_args(["image", "t2i", "fox", option, "pictures"])
        assert args.out_dir == Path("pictures")


def test_i2i_sends_every_ref_and_prints_only_the_path(
    deps, gateway, capsys, tmp_path, ref
) -> None:
    gateway.media = webp(1, 1)
    target = tmp_path / "out.webp"
    argv = ["image", "i2i", "add snow", "--ref", str(ref), "--ref", str(ref)]
    assert run([*argv, "--out-file", str(target)], deps) == 0
    assert capsys.readouterr().out == f"{target}\n"
    assert gateway.turns[0].files == (ref, ref)
    assert gateway.turns[0].prompt == (
        "Edit the attached image into a new image: add snow"
    )


def test_the_default_destination_is_the_current_directory(
    deps, gateway, monkeypatch, tmp_path
) -> None:
    gateway.media = webp(1, 1)
    monkeypatch.chdir(tmp_path)
    assert run(["image", "t2i", "x"], deps) == 0
    assert len(list(tmp_path.glob("muse-t2i-*.webp"))) == 1


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["t2i", " "], "prompt is empty"),
        (["t2i", "x", "--out-file", "a.png"], ".webp"),
        (["i2i", "x", "--ref", "missing.png"], "cannot read image file"),
    ],
)
def test_invalid_input_sends_nothing(
    argv, message, deps, gateway, capsys, monkeypatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert run(["image", *argv], deps) == 2
    assert message in capsys.readouterr().err
    assert gateway.turns == []


def test_out_dir_with_file_suffix_refused(deps, gateway, capsys, tmp_path) -> None:
    target = tmp_path / "fox.png"
    assert run(["image", "t2i", "fox", "--out", str(target)], deps) == 2
    assert gateway.turns == []
    assert not target.exists()
    assert "--out" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        ([], "required: image_command"),
        (["t2i", "x", "--aspect", "4:3"], "invalid choice: '4:3'"),
        (
            ["t2i", "x", "--out", "d", "--out-file", "f.webp"],
            "--out-file: not allowed with argument --out",
        ),
        (["t2i", "x", "--model", "m"], "unrecognized arguments: --model"),
        (["i2i", "x"], "required: --ref"),
    ],
)
def test_a_wrong_image_command_line_exits_2(
    argv, message, deps, gateway, capsys
) -> None:
    with pytest.raises(SystemExit) as exc:
        run(["image", *argv], deps)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err
    assert gateway.turns == []


def test_i2i_lists_every_file_it_cannot_use(deps, gateway, capsys, tmp_path) -> None:
    text = tmp_path / "notes.png"
    text.write_bytes(b"not an image")
    missing = tmp_path / "missing.png"
    argv = ["image", "i2i", "x"]
    for ref in (text, missing, tmp_path):
        argv += ["--ref", str(ref)]
    assert run(argv, deps) == 2
    detail = json.loads(capsys.readouterr().err)["detail"]
    assert f"not a PNG, JPEG or WebP image: {text}" in detail
    assert f"cannot read image file: {missing}" in detail
    assert f"cannot read image file: {tmp_path}" in detail
    assert gateway.turns == []


def test_a_prompt_that_is_not_valid_text_is_refused_before_sending(
    deps, gateway, tmp_path, capsys
) -> None:
    argv = ["image", "t2i", "hi \udc80", "--out", str(tmp_path), "--json"]
    assert run(argv, deps) == 2
    assert json.loads(capsys.readouterr().out)["error"]["type"].endswith(
        "invalid-input"
    )
    assert gateway.turns == []
