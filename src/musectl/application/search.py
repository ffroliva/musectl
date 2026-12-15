"""Search the cached conversations, with no network."""

from __future__ import annotations

from dataclasses import dataclass

from musectl.application.ports import CachePort
from musectl.domain.problem import invalid_input
from musectl.domain.search import ChatScope, SearchHit, SearchQuery

LIMIT_MAX = 200


@dataclass(frozen=True)
class SearchResult:
    hits: list[SearchHit]
    cached_chats: int  # tells "no match" apart from "nothing cached yet"


def search_messages(
    cache: CachePort, text: str, limit: int, conversation: ChatScope
) -> SearchResult:
    query = SearchQuery.parse(text)
    if not 1 <= limit <= LIMIT_MAX:
        raise invalid_input(f"search limit must be between 1 and {LIMIT_MAX}")
    account = cache.last_account_key()
    if account is None:
        return SearchResult([], 0)
    hits = cache.search(account, query, limit, conversation)
    return SearchResult(hits, len(cache.conversations(account, 10**6)))
