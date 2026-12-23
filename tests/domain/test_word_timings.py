import unicodedata
from itertools import pairwise

import pytest


def test_align_keeps_recognised_times_but_uses_script_tokens() -> None:
    from musectl.domain.word_timings import align_words

    result = align_words(
        ["Hello", "world"],
        [("hello", 0.10, 0.35), ("world!", 0.40, 0.75)],
        duration_ms=1000,
    )
    assert result == [
        {"text": "Hello", "start_ms": 100, "end_ms": 350},
        {"text": "world", "start_ms": 400, "end_ms": 750},
    ]


def test_align_interpolates_an_unmatched_script_token_between_neighbours() -> None:
    from musectl.domain.word_timings import align_words

    result = align_words(
        ["one", "extra", "three"],
        [("one", 0.0, 0.2), ("three", 0.6, 0.9)],
        duration_ms=1000,
    )
    assert result[1] == {"text": "extra", "start_ms": 200, "end_ms": 600}


def test_align_refuses_audio_when_recognised_words_mostly_do_not_match() -> None:
    from musectl.domain.problem import MuseProblem
    from musectl.domain.word_timings import align_words

    with pytest.raises(MuseProblem) as exc:
        align_words(["alpha", "beta", "gamma", "delta"], [("noise", 0, 1)], 1000)
    assert exc.value.problem.type.endswith("#timings-unmatched")


@pytest.mark.parametrize("script", ["(Hello), world!", "你好，世界！"])
def test_tokens_keep_punctuation_and_cover_valid_monotonic_times(script: str) -> None:
    from musectl.domain.word_timings import align_words, script_tokens

    tokens = script_tokens(script)
    recognized = [(token, 0.1 * i, 0.1 * i + 0.05) for i, token in enumerate(tokens)]
    result = align_words(tokens, recognized, 100)
    assert [row["text"] for row in result] == tokens
    assert all(row["start_ms"] >= 0 for row in result)
    assert all(row["end_ms"] >= row["start_ms"] for row in result)
    assert all(a["start_ms"] <= b["start_ms"] for a, b in pairwise(result))


def test_equal_recognised_starts_and_times_past_duration_are_clamped() -> None:
    from musectl.domain.word_timings import align_words

    result = align_words(["one", "two"], [("one", 0.5, 2), ("two", 0.5, 3)], 1000)
    assert result == [
        {"text": "one", "start_ms": 500, "end_ms": 1000},
        {"text": "two", "start_ms": 500, "end_ms": 1000},
    ]


@pytest.mark.parametrize(
    ("script", "tokens"),
    [
        ("a—b", ["a—", "b"]),
        ("well-known, (yes)!", ["well-", "known,", "(yes)!"]),
        ('"Hello," she said.', ['"Hello,"', "she", "said."]),
    ],
)
def test_punctuation_between_two_words_belongs_to_the_first_only(
    script: str, tokens: list[str]
) -> None:
    from musectl.domain.word_timings import script_tokens

    assert script_tokens(script) == tokens


def test_apostrophe_styles_match() -> None:
    from musectl.domain.word_timings import align_words

    result = align_words(["don’t"], [("don't", 0.1, 0.2)], 1000)
    assert result[0]["start_ms"] == 100


def test_unmatched_detail_counts_and_names_the_unspaced_script_limit() -> None:
    from musectl.domain.problem import MuseProblem
    from musectl.domain.word_timings import align_words

    with pytest.raises(MuseProblem) as exc:
        align_words(["你好世界"], [("你", 0, 1), ("好", 1, 2)], 2000)
    detail = exc.value.problem.detail
    assert "0 of 1" in detail
    assert "without spaces" in detail


def test_script_words_follow_the_speaker_parser_of_the_request() -> None:
    from musectl.domain.speech import Speaker, SpeechRequest
    from musectl.domain.word_timings import script_words

    speakers = (Speaker("Mary Ann", "A"), Speaker("Bo", "B"))
    request = SpeechRequest(
        "\ufeffMary Ann : Hi: there.\n\nBo:  Yes—no.", speakers=speakers
    )
    assert script_words(request) == [
        ("Hi:", "Mary Ann"),
        ("there.", "Mary Ann"),
        ("Yes—", "Bo"),
        ("no.", "Bo"),
    ]
    assert script_words(SpeechRequest("\ufeffHello.", voice="A")) == [("Hello.", None)]


def test_combining_marks_and_joiners_stay_inside_their_word() -> None:
    from musectl.domain.word_timings import align_words, script_tokens

    decomposed = unicodedata.normalize("NFD", "résumé")
    assert script_tokens("हिन्दी भाषा") == ["हिन्दी", "भाषा"]
    assert script_tokens(f"{decomposed}, क\u094d\u200dष") == [
        f"{decomposed},",
        "क\u094d\u200dष",
    ]
    assert align_words([decomposed], [("résumé", 0.1, 0.2)], 1000)[0]["start_ms"] == 100
