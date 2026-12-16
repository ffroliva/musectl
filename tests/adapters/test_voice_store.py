from datetime import UTC, datetime

import pytest

from musectl.adapters.voice_store import JsonVoiceStore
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
        (
            '{"version": 1, "fetched_at": "2026-12-16", "voices": [{"id": "a", "name": 5,'
            ' "gender": "", "accent": "", "tone": "", "description": ""}]}'
        ),
    ],
)
def test_a_missing_or_unreadable_file_reads_as_nothing_saved(tmp_path, text):
    path = tmp_path / "voices.json"
    if text:
        path.write_text(text, encoding="utf-8")
    assert JsonVoiceStore(path).load() is None


def test_a_home_that_cannot_be_written_reports_false(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a folder", encoding="utf-8")
    assert JsonVoiceStore(blocker / "voices.json").save(CATALOG) is False


def test_a_saved_catalog_reports_true(tmp_path):
    assert JsonVoiceStore(tmp_path / "voices.json").save(CATALOG) is True
