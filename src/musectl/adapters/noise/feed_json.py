"""Parse Feed replies."""

from datetime import UTC, datetime
from pathlib import PurePosixPath

from musectl.domain.feed import FeedItem, FeedMedia
from musectl.domain.problem import protocol_changed
from musectl.domain.terminal import terminal_safe


def _date(value: object) -> datetime:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError
    return datetime.fromtimestamp(value / 1000, UTC)


def parse_feed(payload: object) -> list[FeedItem]:
    if not isinstance(payload, dict) or not isinstance(payload.get("result"), dict):
        raise protocol_changed("Feed reply has an unexpected shape")
    days = payload["result"].get("days")
    if not isinstance(days, list):
        raise protocol_changed("Feed reply has an unexpected shape")
    items: list[FeedItem] = []
    for day in days:
        items.extend(_day_items(day))
    return items


def _day_items(day: object) -> list[FeedItem]:
    if not isinstance(day, dict) or not isinstance(day.get("editions", []), list):
        return []
    return [
        item for edition in day.get("editions", []) for item in _edition_items(edition)
    ]


def _edition_items(edition: object) -> list[FeedItem]:
    if not isinstance(edition, dict) or not isinstance(edition.get("units", []), list):
        return []
    return [
        item
        for unit in edition.get("units", [])
        if (item := _unit_item(unit, edition)) is not None
    ]


def _unit_item(unit: object, edition: dict) -> FeedItem | None:
    if not isinstance(unit, dict) or not unit.get("unit_id"):
        return None
    try:
        created = _date(unit.get("created_at_ms"))
        updated = (
            _date(unit["updated_at_ms"])
            if unit.get("updated_at_ms") is not None
            else None
        )
    except (TypeError, ValueError, OSError, OverflowError):
        return None
    attachment = unit.get("attachment") or {}
    return FeedItem(
        str(unit["unit_id"]),
        terminal_safe(str(unit.get("edition_kind", edition.get("kind", "feed"))), 200),
        terminal_safe(unit["title"], 500)
        if isinstance(unit.get("title"), str)
        else None,
        terminal_safe(str(unit.get("body_md", "")), 100_000),
        created,
        updated,
        tuple(_media(attachment)),
    )


def _media(attachment: object) -> list[FeedMedia]:
    media: list[FeedMedia] = []
    if not isinstance(attachment, dict):
        return media
    value = attachment.get("hero_image_url")
    if isinstance(value, str):
        media.append(FeedMedia("hero_image", PurePosixPath(value).name))
    for value in attachment.get("media_items", []):
        if isinstance(value, dict) and isinstance(value.get("url"), str):
            media.append(
                FeedMedia(
                    str(value.get("kind", "media")), PurePosixPath(value["url"]).name
                )
            )
    for value in attachment.get("image_urls", []):
        if isinstance(value, str):
            media.append(FeedMedia("image", PurePosixPath(value).name))
    return media
