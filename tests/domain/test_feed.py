from datetime import UTC, datetime

from musectl.domain.feed import FeedItem, FeedMedia, render_markdown


def test_markdown_keeps_clean_values_and_basenames():
    item = FeedItem(
        "i",
        "kind",
        "title",
        "line one\nline two",
        datetime(2025, 1, 1, tzinfo=UTC),
        None,
        (FeedMedia("image", "image-secret"),),
    )
    rendered = render_markdown([item])
    assert "line one\nline two" in rendered
    assert "- media: image image-secret" in rendered
