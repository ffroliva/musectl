"""The redacted reply shapes in ``fixtures/`` against the parsers that read them.

Each fixture keeps the key names and value types of a live reply; every value is synthetic.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from musectl.adapters.noise.conversation_json import parse_history
from musectl.adapters.noise.library_json import (
    parse_library,
    parse_listing,
    parse_spaces,
    parse_stat,
)
from musectl.domain.library import EntryKind, LibraryView, WorkspacePath

FIXTURES = Path(__file__).parent / "fixtures"
_URL = re.compile(r"https?://([^/]+)")


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _strings(value: object) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [value] if isinstance(value, str) else []


@pytest.mark.parametrize("name", sorted(p.name for p in FIXTURES.glob("*.json")))
def test_fixture_urls_use_reserved_hosts(name: str) -> None:
    hosts = {m for s in _strings(_load(name)) for m in _URL.findall(s)}
    assert all(host.endswith(".invalid") for host in hosts)


@pytest.mark.parametrize(
    ("view", "count"),
    [(LibraryView.IMAGES, 1), (LibraryView.VIDEOS, 1)],
)
def test_media_preset_reply_parses(view: LibraryView, count: int) -> None:
    page = parse_library(_load("fs_library_media.json"), view)

    assert len(page.items) == count
    assert page.has_more is True


def test_media_preset_audio_entry_has_no_media_object() -> None:
    page = parse_library(_load("fs_library_media.json"), LibraryView.AUDIO)

    assert [item.title for item in page.items] == ["fake-speech.mp3"]
    assert page.items[0].mime_type is None


def test_audio_filter_keeps_audio_media_even_with_extension() -> None:
    page = parse_library(
        {
            "ok": True,
            "result": {
                "entries": [
                    {
                        "name": "x.mp3",
                        "path": "workspace/x.mp3",
                        "size": 3,
                        "modified_ms": 0,
                        "media": {"kind": "audio", "mime_type": "audio/mpeg"},
                    }
                ],
                "has_more": False,
                "total": 1,
            },
        },
        LibraryView.AUDIO,
    )
    assert [item.title for item in page.items] == ["x.mp3"]


def test_artifacts_preset_reply_parses_as_documents() -> None:
    page = parse_library(_load("fs_library_artifacts.json"), LibraryView.DOCUMENTS)

    assert [item.title for item in page.items] == ["fake-note.md", "fake-text.txt"]


def test_root_listing_parses() -> None:
    entries = parse_listing(_load("fs_list_root.json"), WorkspacePath.ROOT)

    assert [e.kind for e in entries] == [EntryKind.FOLDER, EntryKind.FILE]


def test_stat_reply_parses() -> None:
    assert parse_stat(_load("fs_stat.json")).size == 1024


def test_empty_spaces_reply_parses() -> None:
    assert parse_spaces(_load("spaces_v2.json")) == ()


def test_raw_reply_honours_range() -> None:
    raw = _load("fs_raw_headers.json")

    assert raw["range_0_15"]["status"] == 206
    assert "content-range" in raw["range_0_15"]["header_names"]
    assert "accept-ranges" in raw["whole"]["header_names"]


def test_chat_history_with_media_parses() -> None:
    page = parse_history(_load("chat_history_media.json"), None)

    assert [m.id for m in page.transcript.messages] == [
        "fake-message-1",
        "fake-message-2",
        "fake-message-3",
    ]
    second = next(m for m in page.transcript.messages if m.id == "fake-message-2")
    assert [link.source for link in second.media].count(
        "workspace/imagine_media/fake-image.webp"
    ) == 1


def test_missing_flag_survives_a_duplicate_image_path() -> None:
    # The recorded event names one image twice: in `image_path` (no flag) and in
    # `data.images[]` (with `missing`); the flag must not be lost to de-duplication.
    history = _load("chat_history_media.json")
    history["result"]["chat_events"][1]["payload"]["data"]["images"][0]["missing"] = (
        True
    )
    page = parse_history(history, None)

    second = next(m for m in page.transcript.messages if m.id == "fake-message-2")
    (link,) = [
        m for m in second.media if m.source == "workspace/imagine_media/fake-image.webp"
    ]
    assert link.missing is True


def test_feed_units_carry_unique_ids_and_timestamps() -> None:
    days = _load("feed.json")["result"]["days"]
    units = [u for d in days for e in d["editions"] for u in e["units"]]

    assert len({u["unit_id"] for u in units}) == len(units)
    assert all(isinstance(u["created_at_ms"], int) for u in units)
