from dataclasses import FrozenInstanceError

import pytest

from musectl.domain.conversation import ConversationId, Cursor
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
