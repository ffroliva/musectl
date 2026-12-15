"""Feed values and Markdown rendering."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class FeedMedia:
    kind: str
    name: str


@dataclass(frozen=True)
class FeedItem:
    id: str
    kind: str
    title: str | None
    text: str
    created_at: datetime
    updated_at: datetime | None
    media: tuple[FeedMedia, ...]


def render_markdown(items: list[FeedItem]) -> str:
    blocks = []
    for item in items:
        lines = [
            f"## {item.title or item.kind} — {item.created_at.isoformat()}",
            "",
            item.text,
        ]
        lines.extend(f"- media: {m.kind} {m.name}" for m in item.media)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
