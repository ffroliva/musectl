import asyncio
import json

import pytest

from musectl.cli import run


def test_speak_returns_handler_result(deps, tmp_path) -> None:
    from musectl.cli.voice import speak

    result = asyncio.run(
        speak(
            "Hello.",
            voice="Helio",
            speakers=(),
            out_file=None,
            out_dir=tmp_path,
            cost=False,
            source="mcp",
            deps=deps,
        )
    )
    assert result.data["status"] == "ok"
    assert deps.history.runs(10, False)[0].source == "mcp"


def test_tts_handler_records_cli_source(deps, gateway, tmp_path) -> None:
    assert (
        run(
            ["voice", "tts", "Hello.", "--voice", "Helio", "--out-dir", str(tmp_path)],
            deps,
        )
        == 0
    )
    assert deps.history.runs(10, False)[0].source == "cli"


def test_speak_refuses_both_output_destinations(deps, tmp_path) -> None:
    from musectl.cli.voice import speak
    from musectl.domain.problem import MuseProblem

    with pytest.raises(MuseProblem) as exc:
        asyncio.run(
            speak(
                "Hello.",
                voice=None,
                speakers=(),
                out_file=tmp_path / "x.mp3",
                out_dir=tmp_path,
                cost=False,
                source="mcp",
                deps=deps,
            )
        )
    assert exc.value.problem.type.endswith("#invalid-input")


def test_tts_json_reports_saved_path_and_format(deps, capsys, tmp_path) -> None:
    assert (
        run(
            [
                "voice",
                "tts",
                "Hello there.",
                "--voice",
                "Helio",
                "--out-dir",
                str(tmp_path),
                "--json",
            ],
            deps,
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert result["format"] == "mp3"
    assert result["bytes"] > 0


def test_tts_cost_json_reports_usage_percentages(deps, capsys, tmp_path) -> None:
    argv = [
        "voice",
        "tts",
        "Hello.",
        "--voice",
        "Helio",
        "--out-dir",
        str(tmp_path),
        "--json",
        "--cost",
    ]
    assert run(argv, deps) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["usage_before_percent"] == result["usage_after_percent"] == 1


def test_voice_requires_subcommand(deps) -> None:
    with pytest.raises(SystemExit) as exc:
        run(["voice"], deps)
    assert exc.value.code == 2


def test_text_and_file_are_mutually_required(deps, capsys) -> None:
    assert run(["voice", "tts", "--voice", "Helio"], deps) == 2
    assert "TEXT" in capsys.readouterr().err


def test_unreadable_and_non_utf8_text_files_are_refused(deps, tmp_path, capsys) -> None:
    missing = tmp_path / "missing.txt"
    assert (
        run(["voice", "tts", "--text-file", str(missing), "--voice", "Helio"], deps)
        == 2
    )
    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff")
    assert run(["voice", "tts", "--text-file", str(bad), "--voice", "Helio"], deps) == 2
    assert "UTF-8" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("name", "saved"), [("clip", "clip.mp3"), ("clip.MP3", "clip.MP3")]
)
def test_tts_format_comes_from_the_bytes(
    name, saved, deps, gateway, capsys, tmp_path
) -> None:
    target = tmp_path / name
    argv = ["voice", "tts", "Hello.", "--voice", "Helio", "--out-file", str(target)]
    assert run([*argv, "--json"], deps) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["format"] == "mp3"
    assert result["path"] == str(tmp_path / saved)
    assert result["bytes"] == len(gateway.media)


def test_tts_speakers_build_a_conversation(deps, gateway, tmp_path) -> None:
    argv = ["voice", "tts", "A: hi\nB: hello", "--out-dir", str(tmp_path)]
    assert (
        run([*argv, "--speaker", "A=Helio", "--speaker", "B=Calming Shawl"], deps) == 0
    )
    prompt = gateway.turns[0].prompt
    assert "--speaker A=Helio\n--speaker B=Calming Shawl\n" in prompt


def test_tts_reads_text_file_and_prints_only_the_path(
    deps, gateway, capsys, tmp_path
) -> None:
    script = tmp_path / "script.txt"
    script.write_text("Hello from a file.", encoding="utf-8")
    target = tmp_path / "out.mp3"
    argv = ["voice", "tts", "--text-file", str(script), "--voice", "Helio"]
    assert run([*argv, "--out-file", str(target)], deps) == 0
    assert capsys.readouterr().out == f"{target}\n"
    assert '--text "Hello from a file."' in gateway.turns[0].prompt


def test_tts_refuses_a_non_mp3_out_file_before_sending(
    deps, gateway, capsys, tmp_path
) -> None:
    target = tmp_path / "x.wav"
    argv = ["voice", "tts", "Hello.", "--voice", "Helio", "--out-file", str(target)]
    assert run(argv, deps) == 2
    assert ".mp3" in capsys.readouterr().err
    assert gateway.turns == []
    assert not target.exists()
