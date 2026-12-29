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


def _has_result(answer: Message, kind: MediaKind) -> bool:
    if kind is MediaKind.VIDEO:
        # An image alone may be a preview of a clip still in progress.
        return answer.role is MessageRole.ASSISTANT and any(
            not link.missing and link.kind in ("audio", "video")
            for link in answer.media
        )
    return bool(answer.media or answer.unknown_media)


def owes_a_file(messages: Sequence[Message], now: datetime, kind: MediaKind) -> bool:
    """Whether Muse may still owe a file for a recent prompt.

    A late file names no prompt. One that arrived after ours would look like ours.
    """
    return any(
        m.role is MessageRole.USER
        and m.created_at is not None
        and now - m.created_at <= STILL_RUNNING
        and not any(_has_result(a, kind) for a in answers_to(messages, m.id))
        for m in messages
    )


def before(messages: Sequence[Message], accepted: str) -> tuple[Message, ...]:
    """The messages in front of the accepted prompt."""
    return tuple(takewhile(lambda m: m.id != accepted, messages))


def answers_to(
    messages: Sequence[Message], accepted: str, *, video: bool = False
) -> tuple[Message, ...]:
    """Muse's messages between the accepted prompt and the next prompt."""
    index = len(before(messages, accepted))
    if index == len(messages) or (
        video and messages[index].role is not MessageRole.USER
    ):
        return ()
    following = messages[index + 1 :]
    answers = takewhile(lambda m: m.role is not MessageRole.USER, following)
    # One without a number is sorted last, wherever it belongs.
    return tuple(m for m in answers if m.event_seq is not None)


def _check_video(message: Message) -> None:
    clips = [link for link in message.media if link.kind == "video"]
    if (
        message.unknown_media
        or len(message.generated_videos) > 1
        or (clips and message.role is not MessageRole.ASSISTANT)
        or any(link.missing for link in clips)
        or tuple(link.source for link in clips) != message.generated_videos
    ):
        raise ambiguous_result("Muse did not identify a single generated video")


def result_of(answers: Sequence[Message], kind: MediaKind) -> MediaLink | None:
    """The one file of ``kind`` in ``answers``; two different ones are ambiguous."""
    if kind is MediaKind.VIDEO:
        for message in answers:
            _check_video(message)
    links = {
        link.source: link
        for message in answers
        for link in message.media
        if link.kind == kind.value and not link.missing
    }
    if len(links) > 1:
        raise ambiguous_result(f"Muse answered with {len(links)} {kind} files")
    return next(iter(links.values()), None)
