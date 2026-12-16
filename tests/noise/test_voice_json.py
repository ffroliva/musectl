import pytest

from musectl.adapters.noise.voice_json import parse_voices
from musectl.domain.problem import MuseProblem
from musectl.domain.voice import Voice


def entry(ident: object = "avocado_v2:a", name: object = "Aria", **extra):
    return {
        "id": ident,
        "name": name,
        "gender": "Feminine",
        "accent": "British",
        "tone": "Warm",
        "description": "bright",
        **extra,
    }


def test_reads_every_voice_with_its_fields():
    payload = {
        "ok": True,
        "result": {"current": {}, "voices": [entry(), entry("avocado_v2:h", "Helio")]},
    }
    assert parse_voices(payload) == (
        Voice("avocado_v2:a", "Aria", "Feminine", "British", "Warm", "bright"),
        Voice("avocado_v2:h", "Helio", "Feminine", "British", "Warm", "bright"),
    )


def test_skips_entries_without_a_text_id_or_name_and_blanks_odd_fields():
    payload = {
        "result": {
            "voices": [
                entry(ident=None),
                entry(name=" "),
                "x",
                entry(tone=7, description="line\n\x1b[31mred"),
            ]
        }
    }
    (voice,) = parse_voices(payload)
    assert voice.tone == ""
    assert "\n" not in voice.description
    assert "\x1b" not in voice.description


@pytest.mark.parametrize(
    "payload", [None, {}, {"result": {}}, {"result": {"voices": {}}}]
)
def test_an_unexpected_shape_is_protocol_changed(payload):
    with pytest.raises(MuseProblem) as raised:
        parse_voices(payload)
    assert raised.value.problem.type.endswith("#protocol-changed")


def test_a_list_with_no_valid_voice_is_protocol_changed():
    with pytest.raises(MuseProblem):
        parse_voices({"result": {"voices": [{"id": 1}]}})


def test_an_empty_catalog_is_protocol_changed():
    with pytest.raises(MuseProblem) as raised:
        parse_voices({"result": {"voices": []}})
    assert raised.value.problem.type.endswith("#protocol-changed")
