"""Domain validation for ``musectl chat send`` messages and replies."""

from __future__ import annotations

import math
from dataclasses import FrozenInstanceError

import pytest

from musectl.domain.chat_send import DEFAULT_CHAT_TIMEOUT_S, ChatPrompt, ChatReply
from musectl.domain.conversation import ChatChoice, ConversationId
from musectl.domain.problem import MuseProblem


def test_chat_prompt_and_reply_defaults_and_frozen() -> None:
    prompt = ChatPrompt("What does Auto voice mean?")
    assert prompt == ChatPrompt(
        "What does Auto voice mean?", ChatChoice.MAIN, DEFAULT_CHAT_TIMEOUT_S
    )
    reply = ChatReply("Auto lets Muse choose a voice.", ConversationId("s-1"), True)
    assert (reply.text, reply.chat, reply.media) == (
        "Auto lets Muse choose a voice.",
        ConversationId("s-1"),
        True,
    )
    for obj, field, value in ((prompt, "text", "other"), (reply, "media", False)):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, value)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", "message is empty"),
        ("   \n\t  ", "message is empty"),
        ("bad \ud800 surrogate", "lone surrogates"),
        ("see [docs](https://example.com)", "markdown link or an HTML entity"),
        ("fish &amp; chips", "markdown link or an HTML entity"),
        ("knight&#39;s move", "markdown link or an HTML entity"),
    ],
)
def test_chat_prompt_refuses_invalid_text(text: str, expected: str) -> None:
    with pytest.raises(MuseProblem) as exc:
        ChatPrompt(text)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert expected in exc.value.problem.detail


@pytest.mark.parametrize("timeout_s", [0.0, -1.0, math.nan, math.inf, -math.inf])
def test_chat_prompt_refuses_invalid_timeout(timeout_s: float) -> None:
    with pytest.raises(MuseProblem) as exc:
        ChatPrompt("hello", timeout_s=timeout_s)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert "--timeout" in exc.value.problem.detail


def test_chat_prompt_accepts_plain_brackets_and_ampersands() -> None:
    prompt = ChatPrompt("AT&T [quiet] (ok)", ChatChoice.NEW, 30.0)
    assert (prompt.text, prompt.chat, prompt.timeout_s) == (
        "AT&T [quiet] (ok)",
        ChatChoice.NEW,
        30.0,
    )
