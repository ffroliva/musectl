import json
from pathlib import Path
from time import perf_counter

import pytest

from musectl.adapters.noise.feed_json import parse_feed
from musectl.domain.problem import MuseProblem


def test_parse_feed_reads_units_from_every_edition():
    payload = json.loads((Path(__file__).parent / "fixtures/feed.json").read_text())
    items = parse_feed(payload)
    assert len(items) == 2
    assert [item.id for item in items] == [
        "00000000-0000-4000-8000-0000000000f1",
        "00000000-0000-4000-8000-0000000000f2",
    ]
    assert items[0].media[0].name == "fake"


def test_parser_skips_bad_units_and_sanitises_nullable_server_fields():
    payload = {
        "result": {
            "days": [
                {
                    "editions": [
                        {
                            "kind": "edition",
                            "units": [
                                {
                                    "unit_id": "ok\nheading",
                                    "created_at_ms": 1,
                                    "edition_kind": None,
                                    "title": "title\n# injected",
                                    "body_md": None,
                                    "attachment": {
                                        "media_items": None,
                                        "image_urls": None,
                                    },
                                },
                                {
                                    "unit_id": "media",
                                    "created_at_ms": 1,
                                    "attachment": {
                                        "media_items": [
                                            {
                                                "kind": "hostile\nkind",
                                                "url": "https://h.invalid/a.png",
                                            }
                                        ]
                                    },
                                },
                                {"unit_id": "skip", "created_at_ms": "bad"},
                            ],
                        }
                    ]
                }
            ]
        }
    }
    item, media_item = parse_feed(payload)
    assert item.id == "okheading"
    assert item.kind == "edition"
    assert item.title == "title# injected"
    assert item.text == ""
    assert item.media == ()
    assert media_item.media[0].kind == "hostilekind"


def test_media_names_exclude_signed_url_query_and_fragment():
    payload = {
        "result": {
            "days": [
                {
                    "editions": [
                        {
                            "units": [
                                {
                                    "unit_id": "id",
                                    "created_at_ms": 1,
                                    "attachment": {
                                        "image_urls": [
                                            "https://h.invalid/p/a.jpg?oh=SIG&oe=1",
                                            "https://h.invalid/p/123_n.jpg?oh=SIG/abc&oe=1",
                                        ]
                                    },
                                }
                            ]
                        }
                    ]
                }
            ]
        }
    }
    [item] = parse_feed(payload)
    assert [media.name for media in item.media] == ["a.jpg", "123_n.jpg"]


def test_reply_with_only_unparseable_units_is_a_protocol_change():
    payload = {
        "result": {
            "days": [
                {"editions": [{"units": [{"unit_id": "bad", "created_at_ms": None}]}]}
            ]
        }
    }
    with pytest.raises(MuseProblem, match="Feed reply contains no valid items"):
        parse_feed(payload)


def test_repeated_unterminated_osc_sequences_are_bounded():
    from musectl.domain.terminal import terminal_safe

    value = "\x1b]" * 100_000
    started = perf_counter()
    terminal_safe(value, 100_000)
    assert perf_counter() - started < 1
