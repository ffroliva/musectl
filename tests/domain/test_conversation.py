from dataclasses import FrozenInstanceError

import pytest

from musectl.domain.conversation import (
    ChatChoice,
    ConversationId,
    Cursor,
    parse_chat_target,
)
from musectl.domain.problem import MuseProblem


@pytest.mark.parametrize("value", ["a", "chat_1", "A.B:c-d"])
def test_id_accepts_shapes(value):
    assert ConversationId.parse(value).value == value


@pytest.mark.parametrize("value", ["", "x" * 129, "a/b", "a b", "\x00"])
def test_id_refuses(value):
    with pytest.raises(MuseProblem):
        ConversationId.parse(value)


def test_cursor_is_monotonic_and_validates():
    assert Cursor(2, "a").advanced_to(Cursor(3, "b")) == Cursor(3, "b")
    assert Cursor(5, "a").advanced_to(Cursor(3, "b")) == Cursor(5, "a")
    with pytest.raises(ValueError):
        Cursor(-1)
    cursor = Cursor()
    field = "event_seq"
    with pytest.raises(FrozenInstanceError):
        setattr(cursor, field, 2)


@pytest.mark.parametrize(
    ("text", "target"),
    [
        ("main", ChatChoice.MAIN),
        ("new", ChatChoice.NEW),
        (
            "cb907425-23ce-413b-a597-eb42988d9af4",
            ConversationId("cb907425-23ce-413b-a597-eb42988d9af4"),
        ),
    ],
)
def test_chat_target_names_main_new_or_an_id(text, target):
    assert parse_chat_target(text) == target


@pytest.mark.parametrize("text", ["", "a/b", "x" * 129])
def test_chat_target_refuses_what_no_chat_can_be(text):
    with pytest.raises(MuseProblem, match="--chat"):
        parse_chat_target(text)
