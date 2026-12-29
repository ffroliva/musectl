"""``musectl search``: find words in the cached conversations, or with ``--live`` on Muse."""

from __future__ import annotations

import argparse

from musectl.application import search as use_cases
from musectl.cli import Deps, Result
from musectl.cli.conversations import _date, _offline_cache, _port, _safe
from musectl.domain.conversation import ConversationId
from musectl.domain.problem import invalid_input
from musectl.domain.search import ChatScope, SearchHit
from musectl.domain.transport import Capability

_LIMIT_DEFAULT = 20
NOTHING_CACHED = "nothing cached yet; run musectl chat sync --all"


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    leaf = sub.add_parser(
        "search",
        help="search the cached conversations, or every chat on Muse with --live",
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
    leaf.add_argument(
        "--live",
        action="store_true",
        help="let Muse search every chat instead of the cache; saves nothing",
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
    if args.live:
        if scope is not None:
            raise invalid_input("--live searches every chat; leave --chat out")
        port = _port(deps, Capability.SEARCH_CONVERSATIONS)
        hits = await use_cases.search_muse(port, args.text, args.limit)
        lines = "\n".join(map(_hit_text, hits)) or "No matches."
        return Result({"hits": list(map(_hit_data, hits))}, lines, transport="noise")
    cache = _offline_cache(args, deps, "search")
    found = use_cases.search_messages(cache, args.text, args.limit, scope)
    empty = NOTHING_CACHED if found.cached_chats == 0 else "No matches."
    text = "\n".join(map(_hit_text, found.hits)) or empty
    data: dict[str, object] = {
        "hits": [_hit_data(hit) for hit in found.hits],
        "cached_chats": found.cached_chats,
    }
    return Result(data, text, transport="cache")
