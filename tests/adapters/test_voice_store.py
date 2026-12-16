from datetime import UTC, datetime

import pytest

from musectl.adapters.voice_store import JsonVoiceStore
from musectl.domain.problem import MuseProblem
from musectl.domain.voice import Voice, VoiceCatalog

CATALOG = VoiceCatalog(
    datetime(2026, 12, 16, 9, 30, tzinfo=UTC),
    (Voice("avocado_v2:a", "Aria", "Feminine", "British", "Warm", "bright — ünïcode"),),
)


def test_a_saved_catalog_reads_back_the_same(tmp_path):
    store = JsonVoiceStore(tmp_path / "home" / "voices.json")
    store.save(CATALOG)
    assert JsonVoiceStore(store.path).load() == CATALOG
    assert not list(store.path.parent.glob(".*.tmp"))


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        '{"version": 2}',
        '{"version": 1, "fetched_at": "x", "voices": []}',
        '{"version": 1, "fetched_at": "2026-12-16", "voices": [{"id": 1}]}',
    ],
)
def test_a_missing_or_unreadable_file_reads_as_nothing_saved(tmp_path, text):
    path = tmp_path / "voices.json"
    if text:
        path.write_text(text, encoding="utf-8")
    assert JsonVoiceStore(path).load() is None


def test_a_file_that_cannot_be_written_is_refused(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a folder", encoding="utf-8")
    with pytest.raises(MuseProblem) as raised:
        JsonVoiceStore(blocker / "voices.json").save(CATALOG)
    assert raised.value.problem.exit_code == 2
