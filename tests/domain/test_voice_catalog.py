from datetime import UTC, datetime

import pytest

from musectl.domain.problem import MuseProblem
from musectl.domain.voice import Voice, VoiceCatalog, VoiceFilter, compare, gender_of


def select(voices, **given):
    return VoiceFilter.parse(**given).apply(voices)


def voice(
    ident: str, name: str, gender="Feminine", accent="British", tone="Warm", text="calm"
):
    return Voice(f"avocado_v2:{ident}", name, gender, accent, tone, text)


ARIA = voice("a", "Aria", text="A warm, bright narrator")
HELIO = voice(
    "h", "Helio", gender="Masculine", accent="American", tone="Dramatic", text="deep"
)
NOVA = voice("n", "nova", gender="Neutral", tone="Soothing", text="soft bedtime reader")
ALL = (HELIO, NOVA, ARIA)


def test_select_without_filters_returns_every_voice_in_name_order():
    assert select(ALL) == [ARIA, HELIO, NOVA]


@pytest.mark.parametrize(
    ("given", "expected"), [("M", [HELIO]), ("feminine", [ARIA]), (" n ", [NOVA])]
)
def test_select_by_gender_takes_the_letter_or_the_word(given, expected):
    assert select(ALL, gender=given) == expected


def test_select_matches_part_of_accent_and_tone_ignoring_case():
    assert select(ALL, accent="brit") == [ARIA, NOVA]
    assert select(ALL, accent="French") == []
    assert select(ALL, tone="DRAMATIC") == [HELIO]


def test_search_needs_every_word_in_the_name_or_description():
    assert select(ALL, search="warm narrator") == [ARIA]
    assert select(ALL, search="NOVA reader") == [NOVA]
    assert select(ALL, search="warm reader") == []


@pytest.mark.parametrize("bad", ["x", "", "male"])
def test_an_unknown_gender_is_refused(bad):
    with pytest.raises(MuseProblem) as raised:
        gender_of(bad)
    assert raised.value.problem.exit_code == 2


def test_a_blank_search_is_refused():
    with pytest.raises(MuseProblem):
        select(ALL, search="   ")


def test_compare_reports_added_removed_and_changed_by_id():
    renamed = voice(
        "h", "Helio", gender="Masculine", accent="American", tone="Calm", text="deep"
    )
    new = voice("z", "Zed")

    changes = compare((ARIA, HELIO, NOVA), (renamed, NOVA, new))

    assert changes.added == (new,)
    assert changes.removed == (ARIA,)
    assert changes.changed == (renamed,)


def test_compare_of_the_same_voices_is_empty():
    changes = compare(ALL, reversed(ALL))
    assert (changes.added, changes.removed, changes.changed) == ((), (), ())


def test_a_catalog_keeps_when_it_was_read():
    when = datetime(2026, 12, 16, tzinfo=UTC)
    assert VoiceCatalog(when, ALL).fetched_at == when
