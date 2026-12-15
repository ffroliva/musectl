from datetime import UTC, datetime

from musectl.domain.feed import FeedItem, FeedMedia, render_markdown


def test_markdown_strips_control_and_keeps_only_basenames():
    item = FeedItem(
        "i",
        "kind",
        "title\x1b]0;bad\x07",
        "line one\x00\nline two",
        datetime(2025, 1, 1, tzinfo=UTC),
        None,
        (FeedMedia("image", "image-secret"),),
    )
    rendered = render_markdown([item])
    assert "\x1b" not in rendered
    assert "line one\nline two" in rendered
    assert "- media: image image-secret" in rendered
