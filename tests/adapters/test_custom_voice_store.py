import os

import pytest

from musectl.adapters.voice_store import JsonCustomVoiceStore
from musectl.domain.custom_voice import CustomVoice
from musectl.domain.problem import MuseProblem

VOICES = (
    CustomVoice("Élodie", "Calming Shawl"),
    CustomVoice("Marcus", "Helio", 70, "deep, calm"),
)


def test_custom_voices_read_back_the_same(tmp_path):
    store = JsonCustomVoiceStore(tmp_path / "home" / "custom-voices.json")
    assert store.load() == ()
    store.save(VOICES)
    assert JsonCustomVoiceStore(store.path).load() == VOICES
    assert [p.name for p in store.path.parent.iterdir()] == ["custom-voices.json"]
    if os.name == "posix":
        assert store.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "[]",
        '{"version": 2, "voices": []}',
        '{"version": 1}',
        '{"version": 1, "voices": [{"name": "Marcus"}]}',
        '{"version": 1, "voices": [{"name": 5, "voice": "Helio"}]}',
        '{"version": 1, "voices": [{"name": "Marcus", "voice": "Helio", "speed": "7"}]}',
        '{"version": 1, "voices": [{"name": "Marcus", "voice": "Helio", "style": 7}]}',
    ],
)
def test_an_unreadable_file_is_refused_and_never_overwritten(tmp_path, text):
    path = tmp_path / "custom-voices.json"
    path.write_text(text, encoding="utf-8")
    store = JsonCustomVoiceStore(path)
    for call in (store.load, lambda: store.save(VOICES)):
        with pytest.raises(MuseProblem) as exc:
            call()
        assert exc.value.problem.exit_code == 2
        assert "custom-voices.json" in exc.value.problem.detail
    assert path.read_text(encoding="utf-8") == text


def test_a_failed_write_is_a_problem_and_keeps_the_file(tmp_path, monkeypatch):
    store = JsonCustomVoiceStore(tmp_path / "custom-voices.json")
    store.save(VOICES[:1])

    def full(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(MuseProblem) as exc:
        store.save(VOICES)
    assert "could not be written" in exc.value.problem.detail
    assert store.load() == VOICES[:1]
    assert [p.name for p in tmp_path.iterdir()] == ["custom-voices.json"]
