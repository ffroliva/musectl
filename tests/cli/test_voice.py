import asyncio
import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from musectl.cli import run
from musectl.domain.custom_voice import CustomVoice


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

    coro = speak(
        "Hello.",
        voice=None,
        speakers=(),
        out_file=tmp_path / "x.mp3",
        out_dir=tmp_path,
        cost=False,
        source="mcp",
        deps=deps,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coro)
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


def test_tts_timings_writes_sidecar_and_reports_path(deps, capsys, tmp_path) -> None:
    class Aligner:
        def check(self):
            return None

        def align(self, audio):
            return 1000, "fr", [("hello", 0.1, 0.4)]

    deps = replace(deps, word_aligner=Aligner())
    target = tmp_path / "hello.mp3"
    assert (
        run(
            [
                "voice",
                "tts",
                "Hello!",
                "--voice",
                "Helio",
                "--out-file",
                str(target),
                "--timings",
                "--json",
            ],
            deps,
        )
        == 0
    )
    body = json.loads(capsys.readouterr().out)
    sidecar = tmp_path / "hello.mp3.words.json"
    assert body["timings_path"] == str(sidecar)
    assert json.loads(sidecar.read_text(encoding="utf-8"))["words"] == [
        {"text": "Hello!", "start_ms": 100, "end_ms": 400}
    ]
    assert json.loads(sidecar.read_text(encoding="utf-8"))["language"] == "fr"


def test_timings_preflight_refuses_before_sending(
    deps, gateway, tmp_path, capsys
) -> None:
    class Aligner:
        def check(self):
            from musectl.domain.problem import invalid_input

            raise invalid_input.not_sent("install timings")

    deps = replace(deps, word_aligner=Aligner())
    code = run(
        [
            "voice",
            "tts",
            "Hello.",
            "--voice",
            "Helio",
            "--timings",
            "--out-dir",
            str(tmp_path),
        ],
        deps,
    )
    assert code == 2
    assert gateway.turns == []
    assert "install timings" in capsys.readouterr().err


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


class FakeAligner:
    """Recognises ``words``, one every 100 ms; ``during`` runs inside ``align``."""

    def __init__(self, words: str = "", error: Exception | None = None) -> None:
        self.words = words.split()
        self.error = error
        self.during = lambda audio: None

    def check(self) -> None:
        return None

    def align(self, audio):
        self.during(audio)
        if self.error:
            raise self.error
        rows = [(w, i / 10, i / 10 + 0.05) for i, w in enumerate(self.words)]
        return 5000, "en", rows


def _timed(deps, aligner, *argv):
    return run(
        ["voice", "tts", *argv, "--timings", "--json"],
        replace(deps, word_aligner=aligner),
    )


@pytest.mark.parametrize(
    "aligner",
    [
        FakeAligner(error=RuntimeError("boom")),
        FakeAligner(error=OSError("library")),
        FakeAligner("entirely different noise"),
    ],
    ids=["raises", "library", "mismatch"],
)
def test_a_timings_failure_reports_the_saved_audio(
    deps, gateway, capsys, tmp_path, aligner
) -> None:
    target = tmp_path / "a.mp3"
    code = _timed(
        deps, aligner, "Hello there.", "--voice", "Helio", "--out-file", str(target)
    )
    body = json.loads(capsys.readouterr().out)
    assert code == 43
    assert str(target) in body["error"]["detail"]
    assert body["record"]["status"] == "ok"
    record = Path(__file__).parents[2] / "schemas" / "generation-record-1.schema.json"
    Draft202012Validator(json.loads(record.read_text(encoding="utf-8"))).validate(
        body["record"]
    )
    assert deps.history.runs(10, False)[0].status == "ok"
    assert target.stat().st_size > 0
    assert len(gateway.turns) == 1


def test_a_sidecar_that_cannot_be_written_keeps_the_audio(
    deps, capsys, tmp_path
) -> None:
    aligner = FakeAligner("hello there")
    aligner.during = lambda audio: audio.with_name("a.mp3.words.json").mkdir()
    target = tmp_path / "a.mp3"
    code = _timed(
        deps, aligner, "Hello there.", "--voice", "Helio", "--out-file", str(target)
    )
    assert code == 43
    assert str(target) in json.loads(capsys.readouterr().out)["error"]["detail"]
    assert target.stat().st_size > 0
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.parametrize(
    ("argv", "speakers"),
    [
        (["Hello there.", "--voice", "Helio"], [None, None]),
        (
            ["Ann: Hello.\nBo: There.", "--speaker", "Ann=A", "--speaker", "Bo=B"],
            ["Ann", "Bo"],
        ),
    ],
    ids=["one-voice", "two-speakers"],
)
def test_the_sidecar_satisfies_the_published_schema(
    deps, capsys, tmp_path, argv, speakers
) -> None:
    schema = Path(__file__).parents[2] / "schemas" / "words-1.schema.json"
    target = tmp_path / "a.mp3"
    code = _timed(deps, FakeAligner("hello there"), *argv, "--out-file", str(target))
    assert code == 0
    sidecar = json.loads((tmp_path / "a.mp3.words.json").read_text(encoding="utf-8"))
    Draft202012Validator(json.loads(schema.read_text(encoding="utf-8"))).validate(
        sidecar
    )
    assert [word.get("speaker") for word in sidecar["words"]] == speakers
    assert sidecar["audio"]["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()


@pytest.mark.parametrize("name", ["lights", "lights.mp3"])
def test_an_existing_sidecar_is_refused_before_sending(
    deps, gateway, capsys, tmp_path, name
) -> None:
    (tmp_path / "lights.mp3.words.json").write_text("mine")
    code = _timed(
        deps,
        FakeAligner("hi"),
        "Hi.",
        "--voice",
        "Helio",
        "--out-file",
        str(tmp_path / name),
    )
    assert code == 2
    assert gateway.turns == []
    assert (tmp_path / "lights.mp3.words.json").read_text() == "mine"


def test_without_the_flag_nothing_changes(deps, capsys, tmp_path, monkeypatch) -> None:
    from musectl import configurator

    monkeypatch.setattr(
        configurator, "word_aligner", lambda: pytest.fail("not asked for")
    )
    target = tmp_path / "a.mp3"
    argv = ["voice", "tts", "Hi.", "--voice", "Helio", "--out-file", str(target)]
    assert run([*argv, "--json"], deps) == 0
    assert "timings_path" not in json.loads(capsys.readouterr().out)
    assert [p.name for p in tmp_path.iterdir()] == ["a.mp3"]


def test_a_byte_order_mark_is_not_part_of_a_speaker_name(deps, tmp_path) -> None:
    script = tmp_path / "script.txt"
    script.write_text("\ufeffAnn: Hello.\nBo: There.", encoding="utf-8")
    argv = ["--text-file", str(script), "--speaker", "Ann=A", "--speaker", "Bo=B"]
    target = tmp_path / "a.mp3"
    aligner = FakeAligner("hello there")
    assert _timed(deps, aligner, *argv, "--out-file", str(target)) == 0
    sidecar = json.loads((tmp_path / "a.mp3.words.json").read_text(encoding="utf-8"))
    assert [word["speaker"] for word in sidecar["words"]] == ["Ann", "Bo"]


def test_a_sidecar_that_appears_meanwhile_names_no_overwrite_flag(
    deps, capsys, tmp_path
) -> None:
    aligner = FakeAligner("hi")
    aligner.during = lambda audio: audio.with_name("a.mp3.words.json").write_text("x")
    target = tmp_path / "a.mp3"
    code = _timed(deps, aligner, "Hi.", "--voice", "Helio", "--out-file", str(target))
    detail = json.loads(capsys.readouterr().out)["error"]["detail"]
    assert code == 43
    assert "--overwrite" not in detail
    assert (tmp_path / "a.mp3.words.json").read_text() == "x"


def test_an_out_file_without_a_name_is_invalid_input(deps, gateway, capsys) -> None:
    code = _timed(deps, FakeAligner(), "Hi.", "--voice", "Helio", "--out-file", ".")
    assert code == 2
    assert gateway.turns == []


def _with_saved(deps, tmp_path, *voices):
    from musectl.adapters.voice_store import JsonCustomVoiceStore

    store = JsonCustomVoiceStore(tmp_path / "home" / "custom-voices.json")
    store.save(voices)
    return replace(deps, custom_voices=lambda: store)


MARCUS = CustomVoice("Marcus", "Helio", 70, "deep, calm")


def test_a_custom_voice_is_sent_with_its_speed_and_style(
    deps, gateway, tmp_path, capsys
) -> None:
    argv = ["voice", "tts", "Hello.", "--voice", "marcus", "--out-dir", str(tmp_path)]
    assert run([*argv, "--json"], _with_saved(deps, tmp_path, MARCUS)) == 0
    assert gateway.turns[0].prompt == (
        "Generate conversation:\n--speaker Narrator=Helio\n"
        '--speaker-description "Narrator=deep, calm"\n'
        '--speed 70\n--format mp3\n--text "Narrator: Hello."'
    )
    body = json.loads(capsys.readouterr().out)
    options = body["record"]["options"]
    asked = {k: options[k] for k in ("voice", "speed", "style", "custom_voice")}
    assert asked == {
        "voice": "Helio",
        "speed": 70,
        "style": "deep, calm",
        "custom_voice": "Marcus",
    }


def test_speakers_use_custom_voices(deps, gateway, tmp_path, capsys) -> None:
    slow = CustomVoice("Slow", "Aria", 70)
    argv = ["voice", "tts", "A: hi\nB: hello", "--out-dir", str(tmp_path), "--json"]
    argv += ["--speaker", "A=Marcus", "--speaker", "B=slow"]
    assert run(argv, _with_saved(deps, tmp_path, MARCUS, slow)) == 0
    assert gateway.turns[0].prompt == (
        "Generate conversation:\n--speaker A=Helio\n--speaker B=Aria\n"
        '--speaker-description "A=deep, calm"\n'
        '--speed 70\n--format mp3\n--text "A: hi\nB: hello"'
    )
    options = json.loads(capsys.readouterr().out)["record"]["options"]
    assert options["speed"] == 70
    assert options["speakers"] == [
        {
            "name": "A",
            "voice": "Helio",
            "style": "deep, calm",
            "custom_voice": "Marcus",
        },
        {"name": "B", "voice": "Aria", "style": None, "custom_voice": "Slow"},
    ]


def test_another_voice_is_sent_as_given_beside_saved_ones(
    deps, gateway, tmp_path
) -> None:
    argv = ["voice", "tts", "Hello.", "--voice", "Helio", "--out-dir", str(tmp_path)]
    assert run(argv, _with_saved(deps, tmp_path, MARCUS)) == 0
    assert gateway.turns[0].prompt == (
        'Generate voice audio: --voice "Helio" --speed 100 --format mp3 --text "Hello."'
    )


def test_custom_voices_that_cannot_be_used_send_nothing(
    deps, gateway, tmp_path, capsys
) -> None:
    saved = _with_saved(deps, tmp_path, MARCUS)
    argv = ["voice", "tts", "A: hi\nB: hello", "--out-dir", str(tmp_path)]
    argv += ["--speaker", "A=Marcus", "--speaker", "B=Aria"]
    assert run(argv, saved) == 2
    assert "one speed" in capsys.readouterr().err
    (tmp_path / "home" / "custom-voices.json").write_text("{", encoding="utf-8")
    argv = ["voice", "tts", "Hello.", "--voice", "Helio", "--out-dir", str(tmp_path)]
    assert run(argv, saved) == 2
    assert "custom-voices.json" in capsys.readouterr().err
    assert gateway.turns == []


def test_the_timings_of_a_styled_voice_hold_no_label(deps, capsys, tmp_path) -> None:
    target = tmp_path / "a.mp3"
    argv = ["Hello.\n\nThere.", "--voice", "Marcus", "--out-file", str(target)]
    saved = _with_saved(deps, tmp_path, MARCUS)
    assert _timed(saved, FakeAligner("hello there"), *argv) == 0
    sidecar = json.loads((tmp_path / "a.mp3.words.json").read_text(encoding="utf-8"))
    assert [w["text"] for w in sidecar["words"]] == ["Hello.", "There."]
    assert all("speaker" not in w for w in sidecar["words"])
