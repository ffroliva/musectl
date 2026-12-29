"""Search the cached conversations, or let Muse search every chat."""

from __future__ import annotations

from dataclasses import dataclass

from musectl.application.ports import CachePort, ConversationPort
from musectl.domain.problem import invalid_input
from musectl.domain.search import ChatScope, SearchHit, SearchQuery

LIMIT_MAX = 200


@dataclass(frozen=True)
class SearchResult:
    hits: list[SearchHit]
    cached_chats: int  # tells "no match" apart from "nothing cached yet"


def _checked(text: str, limit: int) -> SearchQuery:
    if not 1 <= limit <= LIMIT_MAX:
        raise invalid_input(f"search limit must be between 1 and {LIMIT_MAX}")
    return SearchQuery.parse(text)


async def search_muse(port: ConversationPort, text: str, limit: int) -> list[SearchHit]:
    """Ask Muse to search; nothing is read from the cache or saved to it."""
    return await port.search(_checked(text, limit), limit)


def search_messages(
    cache: CachePort, text: str, limit: int, conversation: ChatScope
) -> SearchResult:
    query = _checked(text, limit)
    account = cache.last_account_key()
    if account is None:
        return SearchResult([], 0)
    hits = cache.search(account, query, limit, conversation)
    return SearchResult(hits, cache.cached_chats(account))
