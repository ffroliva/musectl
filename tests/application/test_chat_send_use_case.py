"""Use case tests for ``send_message``."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager

import pytest

from musectl.application.chat_send import send_message
from musectl.domain.chat_send import ChatPrompt, ChatReply
from musectl.domain.conversation import ChatChoice, ConversationId
from musectl.domain.problem import MuseProblem, busy, generation_timeout
from tests.conftest import FakeGateway


def test_send_message_holds_lock_and_sends_once() -> None:
    events: list[str] = []

    @contextmanager
    def lock():
        events.append("enter")
        try:
            yield
        finally:
            events.append("exit")

    class RecordingGateway(FakeGateway):
        async def send_message(self, prompt: ChatPrompt) -> ChatReply:
            events.append(f"send:{prompt.text}")
            return ChatReply("Reply text", ConversationId("s-1"), False)

    prompt = ChatPrompt("Hello", ChatChoice.NEW, 45.0)
    reply = asyncio.run(send_message(prompt, gateway=RecordingGateway(), lock=lock))
    assert reply == ChatReply("Reply text", ConversationId("s-1"), False)
    assert events == ["enter", "send:Hello", "exit"]


def test_send_message_contention_does_not_call_gateway() -> None:
    gateway = FakeGateway()

    @contextmanager
    def held():
        raise busy("another generation is running")
        yield  # pragma: no cover

    coro = send_message(ChatPrompt("Hello"), gateway=gateway, lock=held)
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coro)
    assert exc.value.problem.type.endswith("#busy")
    assert gateway.messages == []


def test_send_message_never_resends_on_failure_and_releases_lock() -> None:
    released = False

    @contextmanager
    def lock():
        nonlocal released
        try:
            yield
        finally:
            released = True

    gateway = FakeGateway()
    gateway.error = generation_timeout("no complete reply within 10 s")

    coro = send_message(ChatPrompt("Hello"), gateway=gateway, lock=lock)
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coro)
    assert exc.value.problem.type.endswith("#generation-timeout")
    assert len(gateway.messages) == 1
    assert released is True
