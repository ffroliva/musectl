"""Parse Feed replies."""

from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import urlsplit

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
    day_editions = [
        day["editions"]
        for day in days
        if isinstance(day, dict) and isinstance(day.get("editions"), list)
    ]
    if days and not day_editions:
        raise protocol_changed("Feed reply has an unexpected shape")
    editions = _valid_editions(days)
    if any(day_editions) and not editions:
        raise protocol_changed("Feed reply has an unexpected shape")
    pairs = [(unit, edition) for edition in editions for unit in edition["units"]]
    items = [item for unit, edition in pairs if (item := _unit_item(unit, edition))]
    if pairs and not items:
        raise protocol_changed("Feed reply contains no valid items")
    return items


def _valid_editions(days: list[object]) -> list[dict]:
    return [
        edition
        for day in days
        if isinstance(day, dict) and isinstance(day.get("editions"), list)
        for edition in day["editions"]
        if isinstance(edition, dict) and isinstance(edition.get("units"), list)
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
        terminal_safe(str(unit["unit_id"]), 100, single_line=True),
        terminal_safe(
            str(unit.get("edition_kind") or edition.get("kind") or "feed"),
            200,
            single_line=True,
        ),
        terminal_safe(unit["title"], 500, single_line=True)
        if isinstance(unit.get("title"), str)
        else None,
        terminal_safe(str(unit.get("body_md") or ""), 100_000),
        created,
        updated,
        tuple(_media(attachment)),
    )


def _media(attachment: object) -> list[FeedMedia]:
    media: list[FeedMedia] = []
    if not isinstance(attachment, dict):
        return media
    value = attachment.get("hero_image_url")
    if isinstance(value, str) and (name := _name(value)):
        media.append(
            FeedMedia("hero_image", terminal_safe(name, 300, single_line=True))
        )
    media_items = attachment.get("media_items")
    for value in media_items if isinstance(media_items, list) else []:
        if (
            isinstance(value, dict)
            and isinstance(value.get("url"), str)
            and (name := _name(value["url"]))
        ):
            media.append(
                FeedMedia(
                    terminal_safe(
                        str(value.get("kind") or "media"), 200, single_line=True
                    ),
                    terminal_safe(name, 300, single_line=True),
                )
            )
    image_urls = attachment.get("image_urls")
    for value in image_urls if isinstance(image_urls, list) else []:
        if isinstance(value, str) and (name := _name(value)):
            media.append(FeedMedia("image", terminal_safe(name, 300, single_line=True)))
    return media


def _name(value: str) -> str | None:
    try:
        path = urlsplit(value).path
    except ValueError:
        return None
    return PurePosixPath(path.split(";", 1)[0]).name
