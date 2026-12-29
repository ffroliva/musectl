"""Which file belongs to a prompt, read from the messages of its chat. No I/O."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from musectl.domain.conversation import MediaLink, Message, MessageRole
from musectl.domain.media import MediaKind
from musectl.domain.problem import ambiguous_result

# The slowest image or video seen in a chat's history came 20 minutes after its prompt.
STILL_RUNNING = timedelta(minutes=25)


def unfinished(messages: Sequence[Message], now: datetime) -> bool:
    """Whether Muse may still owe a file for the newest prompt.

    A late file names no prompt. One that arrived after ours would look like ours.
    """
    asked = [n for n, m in enumerate(messages) if m.role is MessageRole.USER]
    if not asked:
        return False
    question, answers = messages[asked[-1]], messages[asked[-1] + 1 :]
    if question.created_at is None or now - question.created_at > STILL_RUNNING:
        return False
    return not any(m.media or m.unknown_media for m in answers)


def answers_to(messages: Sequence[Message], accepted: str) -> tuple[Message, ...]:
    """Muse's messages between the accepted prompt and the next prompt."""
    ids = [m.id for m in messages]
    if accepted not in ids:
        return ()
    found: list[Message] = []
    for message in messages[ids.index(accepted) + 1 :]:
        if message.role is MessageRole.USER:
            break
        found.append(message)
    return tuple(found)


def result_of(answers: Sequence[Message], kind: MediaKind) -> MediaLink | None:
    """The one file of ``kind`` in ``answers``; two different ones are ambiguous."""
    links = {
        link.source: link
        for message in answers
        for link in message.media
        if link.kind == kind.value and not link.missing
    }
    if len(links) > 1:
        raise ambiguous_result(f"Muse answered with {len(links)} {kind} files")
    return next(iter(links.values()), None)
