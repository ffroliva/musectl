"""Validated text messages sent to Muse chat and their replies."""

from __future__ import annotations

import math
from dataclasses import dataclass

from musectl.domain.conversation import ChatChoice, ChatTarget, ConversationId
from musectl.domain.problem import invalid_input
from musectl.domain.requests import has_chat_altered_text

DEFAULT_CHAT_TIMEOUT_S = 120.0


@dataclass(frozen=True)
class ChatPrompt:
    """One validated plain-text message to send to a Muse chat."""

    text: str
    chat: ChatTarget = ChatChoice.MAIN
    timeout_s: float = DEFAULT_CHAT_TIMEOUT_S

    def __post_init__(self) -> None:
        errors: list[str] = []
        if not self.text.strip():
            errors.append("message is empty")
        if any("\ud800" <= char <= "\udfff" for char in self.text):
            errors.append("the text must not hold lone surrogates")
        if has_chat_altered_text(self.text):
            errors.append(
                "message has a markdown link or an HTML entity: write it as plain text"
            )
        if not (math.isfinite(self.timeout_s) and self.timeout_s > 0):
            errors.append("--timeout must be a positive number of seconds")
        if errors:
            raise invalid_input("; ".join(errors))


@dataclass(frozen=True)
class ChatReply:
    """Muse's text reply to one sent message, and the chat it went to."""

    text: str
    chat: ConversationId | None = None
    media: bool = False
