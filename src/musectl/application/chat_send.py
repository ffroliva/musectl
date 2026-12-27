"""Send one text message to a Muse chat under the generation lock."""

from __future__ import annotations

from collections.abc import Callable

from musectl.application.ports import ChatSendPort, Lock
from musectl.domain.chat_send import ChatPrompt, ChatReply


async def send_message(
    prompt: ChatPrompt,
    *,
    gateway: ChatSendPort,
    lock: Callable[[], Lock],
) -> ChatReply:
    """Send ``prompt`` once under ``lock`` and return Muse's text reply."""
    with lock():
        return await gateway.send_message(prompt)
