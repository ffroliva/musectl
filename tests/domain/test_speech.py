import time
from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from musectl.domain.problem import MuseProblem
from musectl.domain.script import ScriptIssue
from musectl.domain.speech import Speaker, SpeechRequest, parse_speaker


def test_speaker_parse_and_single_prompt() -> None:
    assert parse_speaker("M=Calming Shawl").voice == "Calming Shawl"
    request = SpeechRequest("Hello there.", voice="Helio")
    assert (
        request.prompt()
        == 'Generate voice audio: --voice "Helio" --speed 100 --format mp3 --text "Hello there."'
    )
    assert request.turn().deadline_s == 900.0


def test_multi_speaker_prompt() -> None:
    request = SpeechRequest(
        "Marcus: The keeper left a note.\nElena: What did it say?",
        speakers=(
            parse_speaker("Marcus=avocado_v2:vd2_r82_rep5k_0172_v068_28k_g5k"),
            parse_speaker("Elena=Calming Shawl"),
        ),
    )
    assert request.prompt() == (
        'Generate conversation:\n--speaker Marcus=avocado_v2:vd2_r82_rep5k_0172_v068_28k_g5k\n--speaker Elena=Calming Shawl\n--speed 100\n--format mp3\n--text "Marcus: The keeper left a note.\nElena: What did it say?"'
    )


@pytest.mark.parametrize(
    "kwargs", [{}, {"voice": "x", "speakers": (parse_speaker("A=x"),)}]
)
def test_exactly_one_voice_mode_required(kwargs: dict[str, Any]) -> None:
    detail = _detail("Hello.", **kwargs)
    assert detail.split("; ")[0] == "provide exactly one of voice or speakers"


def test_text_is_normalized_and_quotes_are_smart() -> None:
    request = SpeechRequest(
        '\ufeffHello\r\nthere "friend".', voice="Dramatic Thundercloud"
    )
    assert request.text == 'Hello\nthere "friend".'
    assert "“friend”" in request.prompt()


@pytest.mark.parametrize("arg", ["bad", "=Voice", "Name=", 'Bad"Name=Voice'])
def test_invalid_speaker_arguments_are_refused(arg: str) -> None:
    with pytest.raises(MuseProblem) as exc:
        parse_speaker(arg)
    assert (
        exc.value.problem.detail
        == "speaker must be Name=Voice with valid name and voice"
    )


@pytest.mark.parametrize(
    "text", [" ", "A: words", "A: words\nUnknown: words", "A: words\nB: "]
)
def test_invalid_multi_voice_scripts_are_refused(text: str) -> None:
    speakers = (parse_speaker("A=one"), parse_speaker("B=two"))
    with pytest.raises(MuseProblem):
        SpeechRequest(text, speakers=speakers)


def _detail(text: str, **kwargs: Any) -> str:
    with pytest.raises(MuseProblem) as exc:
        SpeechRequest(text, **kwargs)
    assert exc.value.problem.type.endswith("#invalid-input")
    return exc.value.problem.detail


def _speakers(*names: str) -> tuple[Speaker, ...]:
    return tuple(Speaker(name, "Helio") for name in names)


def test_silent_declared_speaker_is_refused() -> None:
    detail = _detail("A: words", speakers=_speakers("A", "B"))
    assert detail == "speaker does not speak: B"


def test_undeclared_speaker_is_refused() -> None:
    detail = _detail("A: hi\nB: hi\nCid: hi", speakers=_speakers("A", "B"))
    assert detail == "undeclared speaker: Cid"


def test_unlabelled_line_is_refused() -> None:
    detail = _detail("A: hi\nB: hi\nloose words", speakers=_speakers("A", "B"))
    assert detail == "every non-blank line must be Name: words"


def test_duplicate_speaker_names_are_refused() -> None:
    detail = _detail("A: words", speakers=_speakers("A", "A"))
    assert detail == "speaker names must be distinct"


def test_single_speaker_is_refused() -> None:
    detail = _detail("A: words", speakers=_speakers("A"))
    assert detail == "at least two speakers are required"


def test_every_problem_is_listed_with_script_issues() -> None:
    detail = _detail("A: pay 5\nCid: hi", speakers=_speakers("A", "A"))
    assert "speaker names must be distinct" in detail
    assert "undeclared speaker: Cid" in detail
    assert str(ScriptIssue.DIGITS) in detail


def test_silent_speakers_are_listed_in_declared_order() -> None:
    names = ("Ann", "Bob", "Cid", "Dee", "Eve", "Fay", "Gus")
    detail = _detail("Ann: words", speakers=_speakers(*names))
    assert detail == "; ".join(f"speaker does not speak: {n}" for n in names[1:])


def test_script_issues_are_listed_in_a_stable_order() -> None:
    detail = _detail("PAY NOW 5 $ www.x.io [a] **b**", voice="Helio")
    issues = sorted(
        [
            ScriptIssue.DIGITS,
            ScriptIssue.CURRENCY,
            ScriptIssue.LINK,
            ScriptIssue.TAGS,
            ScriptIssue.MARKDOWN,
            ScriptIssue.SHOUTING,
        ]
    )
    assert detail == "; ".join(issues)


def test_voice_with_colon_and_underscore_is_accepted() -> None:
    assert SpeechRequest("Hello.", voice="avocado_v2:MAI_03").voice


@pytest.mark.parametrize("voice", ["-x", "x --format wav", 'a"b', "a\nb"])
def test_flag_like_or_malformed_voice_is_refused(voice: str) -> None:
    assert _detail("Hello.", voice=voice) == "voice has invalid characters"
    with pytest.raises(MuseProblem):
        parse_speaker(f"A={voice}")


@pytest.mark.parametrize("voice", ["-x", "x --format wav"])
def test_directly_built_speaker_voice_is_validated(voice: str) -> None:
    speakers = (Speaker("A", voice), Speaker("B", "Helio"))
    detail = _detail("A: hi\nB: hi", speakers=speakers)
    assert detail == "speaker voice has invalid characters"


@pytest.mark.parametrize("name", ["--speed 50", "A --speed", "A\nB", 'A"'])
def test_flag_like_or_malformed_name_is_refused(name: str) -> None:
    with pytest.raises(MuseProblem):
        parse_speaker(f"{name}=Helio")
    detail = _detail("B: hi", speakers=_speakers(name, "B"))
    assert (
        detail == f"speaker name has invalid characters; speaker does not speak: {name}"
    )


@pytest.mark.parametrize("line", ["B: x", "B:  x", "B:\tx"])
def test_a_label_then_space_then_words_is_a_line(line: str) -> None:
    assert SpeechRequest(f"A: hi\n{line}", speakers=_speakers("A", "B"))


@pytest.mark.parametrize("line", ["B:", "B: ", "B:  ", "B:x", "B x", ": x"])
def test_a_line_without_label_space_words_is_refused(line: str) -> None:
    detail = _detail(f"A: hi\nB: hi\n{line}", speakers=_speakers("A", "B"))
    assert "every non-blank line must be Name: words" in detail


def test_digits_in_speaker_labels_are_not_spoken_words() -> None:
    speakers = (Speaker("S1", "Helio"), Speaker("S2", "Calming Shawl"))
    assert SpeechRequest("S1: hi\nS2: hello", speakers=speakers)


def test_spoken_words_are_still_checked() -> None:
    detail = _detail("A: hi\nB: 42", speakers=_speakers("A", "B"))
    assert ScriptIssue.DIGITS in detail


def test_spaces_around_a_label_are_stripped_and_sent_normalised() -> None:
    request = SpeechRequest("  A : hi\n\tB  :  there", speakers=_speakers("A", "B"))
    assert request.text == "A: hi\nB:  there"
    assert '--text "A: hi\nB:  there"' in request.prompt()


def test_a_blank_label_with_spaces_is_refused() -> None:
    detail = _detail("A: hi\nB: hi\n  : x", speakers=_speakers("A", "B"))
    assert "every non-blank line must be Name: words" in detail


@pytest.mark.parametrize(
    "text",
    ["A: I work at NASA\nB: NASA, really", "A: OK\nB: OK then", "A: - well\nB: hi"],
)
def test_turns_are_not_joined_when_labels_are_ignored(text: str) -> None:
    assert SpeechRequest(text, speakers=_speakers("A", "B"))


def test_length_limit_counts_the_labels_that_are_sent() -> None:
    text = "Alexandra: a\nB: hi\n" * 250
    detail = _detail(text, speakers=_speakers("Alexandra", "B"))
    assert ScriptIssue.TOO_LONG in detail


def test_a_long_run_of_spaces_is_checked_quickly() -> None:
    speakers = _speakers("A", "B")
    scale = 6
    small = "A: hi\nB: hi\n" + " " * 5_000
    large = "A: hi\nB: hi\n" + " " * (5_000 * scale)
    assert ScriptIssue.TOO_LONG in _detail(small, speakers=speakers)
    assert ScriptIssue.TOO_LONG in _detail(large, speakers=speakers)

    # Compare equal total character volume (2 * scale small runs vs 2 large runs)
    # using process CPU time so OS scheduling stalls under load do not flake.
    # Linear work gives large_cpu <= small_cpu; quadratic work scales by ~scale.
    t0 = time.process_time()
    for _ in range(scale):
        _detail(small, speakers=speakers)
    t1 = time.process_time()
    for _ in range(2):
        _detail(large, speakers=speakers)
    t2 = time.process_time()
    for _ in range(scale):
        _detail(small, speakers=speakers)
    t3 = time.process_time()

    small_cpu = (t1 - t0) + (t3 - t2)
    large_cpu = t2 - t1
    assert large_cpu <= max(small_cpu * 3.0, 0.05), (
        f"super-linear growth on spaces: large={large_cpu:.4f}s, small={small_cpu:.4f}s"
    )


def test_speaker_name_and_voice_are_stripped() -> None:
    assert parse_speaker("Lan = Helio ") == Speaker("Lan", "Helio")


@pytest.mark.parametrize("newline", ["\r", "\r\n", "\u2028"])
def test_every_kind_of_line_break_separates_turns(newline: str) -> None:
    speakers = (Speaker("S1", "Helio"), Speaker("S2", "Calming Shawl"))
    request = SpeechRequest(f"S1: hi{newline}S2: hello", speakers=speakers)
    assert request.text == "S1: hi\nS2: hello"


@pytest.mark.parametrize("voice", ["Helio", None])
def test_many_blank_lines_are_refused_quickly(voice: str | None) -> None:
    # Processor time: the wall clock also counts the other work of a busy machine.
    start = time.process_time()
    speakers = () if voice else _speakers("A", "B")
    text = "A: hi\nB: hi" + "\n" * 40_000
    with pytest.raises(MuseProblem, match="longer than"):
        SpeechRequest(text, voice=voice, speakers=speakers)
    assert time.process_time() - start < 1


def test_punctuation_only_speaker_turn_refused() -> None:
    detail = _detail("A: Hi.\nB: ...", speakers=_speakers("A", "B"))
    assert "line 2" in detail


def test_punctuation_only_speaker_turn_counts_blank_lines() -> None:
    detail = _detail("A: Hi.\n\nB: ?!—", speakers=_speakers("A", "B"))
    assert "line 3" in detail


def test_many_punctuation_only_turns_report_only_the_first_line() -> None:
    detail = _detail("A: Hi.\n" + "B: .\n" * 800, speakers=_speakers("A", "B"))
    assert detail.count("speaker turn has no spoken words") == 1
    assert "line 2: speaker turn has no spoken words" in detail
    assert "line 3:" not in detail


def test_speech_boundaries_and_frozen_objects() -> None:
    assert _detail("   ", voice="Helio") == "text is empty"
    assert SpeechRequest("X marks the spot.", voice="Helio").text == "X marks the spot."
    assert SpeechRequest("  a : hi", voice="Helio").text == "  a : hi"
    req = SpeechRequest("A: Hi.\n\nB: Hello.", speakers=_speakers("A", "B"))
    assert req.text == "A: Hi.\n\nB: Hello."
    assert ScriptIssue.MARKDOWN in _detail(
        "A: hi\nB: hi\n- item", speakers=_speakers("A", "B")
    )

    exact = "A: hi\nB: " + "a" * (4000 - len("A: hi\nB: "))
    assert len(exact) == 4000
    assert SpeechRequest(exact, speakers=_speakers("A", "B")).text == exact
    assert ScriptIssue.TOO_LONG in _detail(exact + "a", speakers=_speakers("A", "B"))

    for obj, field in ((req, "text"), (req.speakers[0], "name")):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, "other")


def test_a_speed_changes_only_the_speed_of_the_prompt() -> None:
    assert (
        SpeechRequest("Hello there.", voice="Helio", speed=70).prompt()
        == 'Generate voice audio: --voice "Helio" --speed 70 --format mp3 --text "Hello there."'
    )


def test_a_styled_voice_is_one_labelled_speaker() -> None:
    request = SpeechRequest(
        'The harbour was "quiet".\n\n  The lights came on.',
        voice="Helio",
        speed=80,
        style="deep, calm, unhurried",
    )
    assert request.prompt() == (
        "Generate conversation:\n--speaker Narrator=Helio\n"
        '--speaker-description "Narrator=deep, calm, unhurried"\n'
        "--speed 80\n--format mp3\n"
        '--text "Narrator: The harbour was “quiet”.\n\nNarrator: The lights came on."'
    )
    assert request.spoken_lines() == [(None, request.text)]


def test_each_styled_speaker_gets_a_description() -> None:
    speakers = (Speaker("A", "Helio"), Speaker("B", "Aria", "bright"))
    assert SpeechRequest("A: Hi.\nB: Hello.", speakers=speakers).prompt() == (
        "Generate conversation:\n--speaker A=Helio\n--speaker B=Aria\n"
        '--speaker-description "B=bright"\n'
        '--speed 100\n--format mp3\n--text "A: Hi.\nB: Hello."'
    )


def test_a_styled_voice_keeps_the_script_checks_of_one_voice() -> None:
    styled: dict[str, Any] = {"voice": "Helio", "style": "calm"}
    assert "speaker labels" in _detail("Lan: hello.", **styled)
    assert "no spoken words" in _detail("Hello.\n...\nBye.", **styled)
    fits = "a" * (4000 - len("Narrator: "))
    assert SpeechRequest(fits, **styled)
    assert "longer than 4000" in _detail(fits + "a", **styled)


@pytest.mark.parametrize("speed", [0, 201, True, "70"])
def test_a_speed_outside_the_range_is_refused(speed: Any) -> None:
    assert "speed must be" in _detail("Hello.", voice="Helio", speed=speed)


@pytest.mark.parametrize(
    "style", ["", " ", 'a"b', "a\nb", "-a", "a --speed 5", "a=b", "a_b", "a" * 201]
)
def test_a_style_that_could_leave_its_quotes_is_refused(style: str) -> None:
    assert "style must be" in _detail("Hello.", voice="Helio", style=style)
    speakers = (Speaker("A", "Helio", style), Speaker("B", "Aria"))
    assert "style must be" in _detail("A: Hi.\nB: Hello.", speakers=speakers)


def test_a_style_for_the_whole_script_needs_one_voice() -> None:
    detail = _detail("A: Hi.\nB: Hello.", speakers=_speakers("A", "B"), style="calm")
    assert detail == "a style for the whole text needs one voice"
