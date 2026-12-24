from typing import Any

import pytest

from musectl.domain.custom_voice import CustomVoice, add, find, remove, speech_request
from musectl.domain.problem import MuseProblem
from musectl.domain.speech import Speaker

MARCUS = CustomVoice("Marcus", "Helio", 70, "deep, calm")
ELENA = CustomVoice("Elena", "Aria")
SLOW = CustomVoice("Slow", "Aria", 70)
CATALOG = ("Helio", "Aria")


def _detail(call: Any, *args: Any, **kwargs: Any) -> str:
    with pytest.raises(MuseProblem) as exc:
        call(*args, **kwargs)
    assert exc.value.problem.type.endswith("#invalid-input")
    return exc.value.problem.detail


def test_a_custom_voice_is_found_without_case() -> None:
    assert find((ELENA, MARCUS), " mARCUS ") is MARCUS
    assert find((ELENA,), "Marcus") is None


@pytest.mark.parametrize("name", ["", " ", " a", "a=b", 'a"', "-a", "a --b", "a" * 51])
def test_a_name_that_is_no_speaker_name_is_refused(name: str) -> None:
    assert "name must be" in _detail(CustomVoice, name, "Helio")


def test_a_bad_base_speed_or_style_is_refused() -> None:
    assert "voice has invalid" in _detail(CustomVoice, "Marcus", 'He"lio')
    assert "speed must be" in _detail(CustomVoice, "Marcus", "Helio", 201)
    assert "style must be" in _detail(CustomVoice, "Marcus", "Helio", 100, 'a"b')


def test_adding_keeps_name_order_and_replaces_only_when_asked() -> None:
    assert add((MARCUS,), ELENA, CATALOG, replace=False) == (ELENA, MARCUS)
    again = CustomVoice("marcus", "Aria")
    assert "--replace" in _detail(add, (MARCUS,), again, CATALOG, replace=False)
    assert add((MARCUS,), again, CATALOG, replace=True) == (again,)


def test_a_name_of_the_catalog_and_an_unknown_base_are_refused() -> None:
    for replace in (False, True):
        taken = CustomVoice("helio", "Aria")
        assert "name of a Muse voice" in _detail(
            add, (), taken, CATALOG, replace=replace
        )
    for base in ("Nobody", "helio"):
        unknown = CustomVoice("Marcus", base)
        assert "not in the saved voice list" in _detail(
            add, (), unknown, CATALOG, replace=False
        )
    nested = CustomVoice("Deep", "Marcus")
    # A later catalog may hold the name of a custom voice.
    for catalog in (CATALOG, (*CATALOG, "Marcus")):
        assert "is a custom voice" in _detail(
            add, (MARCUS,), nested, catalog, replace=False
        )


def test_removing_an_unknown_name_is_refused() -> None:
    assert remove((ELENA, MARCUS), "marcus") == (ELENA,)
    assert "no custom voice" in _detail(remove, (ELENA,), "Marcus")


def test_an_uncustom_voice_is_used_as_given() -> None:
    request = speech_request("Hi.", "Calming Shawl", (), (MARCUS,))
    assert (request.voice, request.speed, request.style) == ("Calming Shawl", 100, None)


def test_a_custom_voice_brings_its_speed_and_style() -> None:
    request = speech_request("Hi.", "marcus", (), (MARCUS,))
    assert (request.voice, request.speed, request.style) == ("Helio", 70, "deep, calm")


def test_custom_voices_of_speakers_share_one_speed() -> None:
    text = "A: Hi.\nB: Hello."
    request = speech_request(
        text, None, (Speaker("A", "Marcus"), Speaker("B", "slow")), (MARCUS, SLOW)
    )
    assert request.speakers == (
        Speaker("A", "Helio", "deep, calm"),
        Speaker("B", "Aria"),
    )
    assert request.speed == 70


def test_different_speeds_in_one_script_are_refused() -> None:
    speakers = (Speaker("A", "Marcus"), Speaker("B", "Calming Shawl"))
    detail = _detail(speech_request, "A: Hi.\nB: Hello.", None, speakers, (MARCUS,))
    assert "one speed" in detail
    assert "A 70, B 100" in detail
