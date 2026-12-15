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


def test_bad_media_url_is_dropped_without_dropping_other_media():
    payload = {
        "result": {
            "days": [
                {
                    "editions": [
                        {
                            "units": [
                                {
                                    "unit_id": "kept",
                                    "created_at_ms": 1,
                                    "attachment": {
                                        "image_urls": [
                                            "http://[abc/x.png",
                                            "https://h.invalid/ok.png",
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
    assert [media.name for media in item.media] == ["ok.png"]


def test_media_name_drops_semicolon_parameters():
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
                                            "https://cdn.example/x.png;sig=SECRET123"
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
    assert item.media[0].name == "x.png"


@pytest.mark.parametrize("day", [{}, {"editions": None}, {"editions": "renamed"}])
def test_nonempty_days_without_editions_are_a_protocol_change(day):
    with pytest.raises(MuseProblem, match="Feed reply has an unexpected shape"):
        parse_feed({"result": {"days": [day]}})


@pytest.mark.parametrize(
    "edition", ["unexpected", {}, {"units": None}, {"units": "renamed"}]
)
def test_edition_without_units_is_a_protocol_change(edition):
    with pytest.raises(MuseProblem, match="Feed reply has an unexpected shape"):
        parse_feed({"result": {"days": [{"editions": [edition]}]}})


def test_empty_days_are_a_valid_empty_feed():
    assert parse_feed({"result": {"days": []}}) == []


def test_day_without_editions_is_a_protocol_change():
    with pytest.raises(MuseProblem, match="Feed reply has an unexpected shape"):
        parse_feed({"result": {"days": [{"local_date": "x"}]}})


def test_day_with_empty_editions_is_a_valid_empty_feed():
    assert parse_feed({"result": {"days": [{"editions": []}]}}) == []


@pytest.mark.parametrize("bad_edition", ["unexpected", {}, {"units": None}])
def test_invalid_edition_is_skipped_when_another_edition_has_units(bad_edition):
    payload = {
        "result": {
            "days": [
                {
                    "editions": [
                        bad_edition,
                        {"units": [{"unit_id": "kept", "created_at_ms": 1}]},
                    ]
                }
            ]
        }
    }
    [item] = parse_feed(payload)
    assert item.id == "kept"


def test_all_editions_without_units_is_a_protocol_change():
    payload = {"result": {"days": [{"editions": [{"units": None}, "unexpected"]}]}}
    with pytest.raises(MuseProblem, match="Feed reply has an unexpected shape"):
        parse_feed(payload)


def test_editions_without_units_are_invalid_when_no_edition_has_units():
    payload = {"result": {"days": [{"editions": ["unexpected", {}]}]}}
    with pytest.raises(MuseProblem, match="Feed reply has an unexpected shape"):
        parse_feed(payload)
