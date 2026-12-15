import pytest

from musectl.adapters.sqlite import CacheStore
from musectl.application.search import search_messages
from musectl.domain.conversation import ConversationId, Transcript
from musectl.domain.problem import MuseProblem
from tests.fake_conversations import ACCOUNT, message


@pytest.fixture
def store(tmp_path):
    return CacheStore(tmp_path / "cache.db", "store")


def test_nothing_cached_gives_no_hits_and_no_chats(store):
    result = search_messages(store, "fox", 20, None)
    assert (result.hits, result.cached_chats) == ([], 0)


def test_hits_and_cached_chat_count(store):
    store.apply_transcript(ACCOUNT, Transcript(None, (message("m1", 1, "a fox"),)))
    store.apply_transcript(
        ACCOUNT, Transcript(ConversationId("s-2"), (message("m2", 1, "a cat"),))
    )
    store.remember_account_key(ACCOUNT)
    result = search_messages(store, "fox", 20, None)
    assert [h.message_id for h in result.hits] == ["m1"]
    assert result.cached_chats == 2


@pytest.mark.parametrize(
    ("text", "limit"), [("", 20), ("x" * 201, 20), ("fox", 0), ("fox", 201)]
)
def test_empty_or_long_query_is_refused(store, text, limit):
    with pytest.raises(MuseProblem):
        search_messages(store, text, limit, None)
    assert not store.path.exists()
