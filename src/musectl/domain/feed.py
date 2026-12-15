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
    from musectl.domain.terminal import terminal_safe

    blocks = []
    for item in items:
        title = terminal_safe(item.title or item.kind, 500)
        text = terminal_safe(item.text, max(500, len(item.text)))
        lines = [f"## {title} — {item.created_at.isoformat()}", "", text]
        lines.extend(
            f"- media: {m.kind} {terminal_safe(m.name, 300)}" for m in item.media
        )
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
