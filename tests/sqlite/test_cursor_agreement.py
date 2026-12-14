"""The cache and the history parser agree on one conversation position."""

import uuid

import pytest

from musectl.adapters.noise.conversation_json import parse_history
from musectl.adapters.sqlite import CacheStore, account_key
from musectl.domain.conversation import (
    ConversationId,
    Message,
    MessageRole,
    Transcript,
    transcript_cursor,
)


def _event(seq: int, ready: bool = True) -> dict[str, object]:
    return {
        "message_id": str(uuid.uuid4()),
        "seq": 900 - seq,  # the top-level seq is not an ordering key
        "role": "assistant",
        "event_name": "message",
        "display_text": f"reply {seq}",
        "display_text_ready": ready,
        "occurred_at_ms": 1_700_000_000_000 + seq,
        "resources": [],
        "payload": {"chat_event_seq": seq, "session_id": "s"},
    }


def test_cache_cursor_equals_parser_cursor(tmp_path):
    chat = ConversationId.parse("chat")
    payload = {
        "ok": True,
        "result": {
            "channel": "web",
            "has_more": False,
            "transcript_revision": 1,
            "chat_events": [_event(4), _event(9), _event(15, ready=False)],
        },
    }
    transcript = parse_history(payload, chat).transcript
    store = CacheStore(tmp_path / "cache.db", "store")
    account = account_key("one")

    saved = store.apply_transcript(account, transcript)

    assert saved == transcript_cursor(transcript)
    assert store.cursor(account, chat) == saved
    assert saved.event_seq == 9


def _message(mid: str, seq: int | None, complete: bool = True) -> Message:
    return Message(mid, MessageRole.ASSISTANT, mid, (), None, complete, seq)


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        ((_message("a", 3), _message("n", None), _message("b", 5)), (5, "b")),
        ((_message("a", 3), _message("n", None, complete=False)), (3, "a")),
        ((_message("n", None), _message("a", 3)), (3, "a")),
    ],
    ids=["complete-none-seq", "incomplete-none-seq-last", "none-seq-first"],
)
def test_messages_without_a_sequence_do_not_move_the_cursor(
    tmp_path, messages, expected
):
    chat = ConversationId.parse("chat")
    transcript = Transcript(chat, messages)
    store = CacheStore(tmp_path / "cache.db", "store")

    saved = store.apply_transcript(account_key("one"), transcript)

    assert transcript_cursor(transcript) == saved
    assert (saved.event_seq, saved.last_message_id) == expected
