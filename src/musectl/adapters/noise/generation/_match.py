"""Which file belongs to a prompt, read from the messages of its chat. No I/O."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import takewhile

from musectl.domain.conversation import MediaLink, Message, MessageRole
from musectl.domain.media import MediaKind
from musectl.domain.problem import ambiguous_result

# The slowest image or video seen in a chat's history came 20 minutes after its prompt.
STILL_RUNNING = timedelta(minutes=25)


def owes_a_file(messages: Sequence[Message], now: datetime) -> bool:
    """Whether Muse may still owe a file for a recent prompt.

    A late file names no prompt. One that arrived after ours would look like ours.
    """
    return any(
        m.role is MessageRole.USER
        and m.created_at is not None
        and now - m.created_at <= STILL_RUNNING
        and not any(a.media or a.unknown_media for a in answers_to(messages, m.id))
        for m in messages
    )


def before(messages: Sequence[Message], accepted: str) -> tuple[Message, ...]:
    """The messages in front of the accepted prompt."""
    return tuple(takewhile(lambda m: m.id != accepted, messages))


def answers_to(messages: Sequence[Message], accepted: str) -> tuple[Message, ...]:
    """Muse's messages between the accepted prompt and the next prompt."""
    following = messages[len(before(messages, accepted)) + 1 :]
    answers = takewhile(lambda m: m.role is not MessageRole.USER, following)
    # One without a number is sorted last, wherever it belongs.
    return tuple(m for m in answers if m.event_seq is not None)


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
