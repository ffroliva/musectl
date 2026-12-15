"""``musectl search``: find words in the cached conversations, with no network."""

from __future__ import annotations

import argparse

from musectl.application import search as use_cases
from musectl.cli import Deps, Result
from musectl.cli.conversations import _cache, _date, _safe
from musectl.domain.conversation import ConversationId
from musectl.domain.search import ChatScope, SearchHit

_LIMIT_DEFAULT = 20
NOTHING_CACHED = "nothing cached yet; run musectl chat sync --all"


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    leaf = sub.add_parser(
        "search", help="search the cached conversations, with no network"
    )
    leaf.add_argument("text", help="words every match must hold")
    leaf.add_argument(
        "--chat", help="search only this conversation id, or main for the main chat"
    )
    leaf.add_argument(
        "--limit",
        type=int,
        default=_LIMIT_DEFAULT,
        help=f"maximum matches, 1 to {use_cases.LIMIT_MAX} (default: {_LIMIT_DEFAULT})",
    )
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(handler=_search)


def _scope(chat: str | None) -> ChatScope:
    if chat is None or chat == "main":
        return chat
    return ConversationId.parse(chat)


def _hit_data(hit: SearchHit) -> dict[str, object]:
    return {
        "conversation_id": hit.conversation_id,
        "conversation_title": hit.conversation_title,
        "message_id": hit.message_id,
        "role": hit.role.value,
        "created_at": _date(hit.created_at),
        "snippet": hit.snippet,
        "media_kinds": list(hit.media_kinds),
        "removed": hit.removed,
    }


def _hit_text(hit: SearchHit) -> str:
    parts = [
        _safe(hit.conversation_id or "main", 200),
        _safe(hit.message_id, 200),
        hit.role.value,
        _date(hit.created_at) or "-",
    ]
    if hit.removed:
        parts.append("(removed)")
    parts.append(_safe(hit.snippet))
    parts += [f"[{_safe(kind, 20)}]" for kind in hit.media_kinds]
    return " ".join(parts)


async def _search(args: argparse.Namespace, deps: Deps) -> Result:
    scope = _scope(args.chat)
    cache = _cache(deps, required=True)
    assert cache is not None  # noqa: S101 - required above
    found = use_cases.search_messages(cache, args.text, args.limit, scope)
    empty = NOTHING_CACHED if found.cached_chats == 0 else "No matches."
    text = "\n".join(map(_hit_text, found.hits)) or empty
    data: dict[str, object] = {
        "hits": [_hit_data(hit) for hit in found.hits],
        "cached_chats": found.cached_chats,
    }
    return Result(data, text, transport="cache")
