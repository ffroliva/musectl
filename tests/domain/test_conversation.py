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
    assert Cursor(2, 4, "a").advanced_to(Cursor(3, 1, "b")) == Cursor(3, 4, "b")
    with pytest.raises(ValueError):
        Cursor(-1)
    with pytest.raises(FrozenInstanceError):
        field = "stream_seq"
        setattr(Cursor(), field, 2)
