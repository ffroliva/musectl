import json
from pathlib import Path

from musectl.adapters.noise.feed_json import parse_feed


def test_parse_feed_reads_units_from_every_edition():
    payload = json.loads((Path(__file__).parent / "fixtures/feed.json").read_text())
    items = parse_feed(payload)
    assert len(items) == 2
    assert [item.id for item in items] == [
        "00000000-0000-4000-8000-0000000000f1",
        "00000000-0000-4000-8000-0000000000f2",
    ]
    assert items[0].media[0].name == "fake"
