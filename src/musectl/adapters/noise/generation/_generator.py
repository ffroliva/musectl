"""Sends one prompt over the Noise connection and waits for its file."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime

from musectl.adapters.noise.connection import HatchConnection
from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.generation._match import (
    answers_to,
    result_of,
    unfinished,
)
from musectl.adapters.noise.rpc import ROUTES, follow
from musectl.domain.conversation import ChatChoice, ConversationId, MediaLink, Message
from musectl.domain.library import WorkspaceFile, WorkspacePath
from musectl.domain.links import without_links
from musectl.domain.media import MAX_BYTES, Generated, MediaKind, Turn
from musectl.domain.problem import (
    MuseProblem,
    busy,
    capture_failed,
    generation_timeout,
    invalid_input,
    no_media,
    submit_unconfirmed,
)

_PAGE = 20  # messages per history read; one prompt and its answer are two to four


@dataclass(frozen=True)
class Waits:
    """Seconds; tests shorten them."""

    accept: float = 30.0  # until Muse names the accepted prompt
    poll: float = 3.0
    audio_quiet: float = 30.0  # a text-only answer unchanged this long is final
    media_quiet: float = 180.0  # Muse may still be drawing

    def quiet(self, kind: MediaKind) -> float:
        return self.audio_quiet if kind is MediaKind.AUDIO else self.media_quiet


class NoiseGenerator:
    """``MediaGeneratorPort`` over Noise, for prompts without attached files.

    The prompt is sent once. After that only reads are made, and only reads are repeated.
    """

    def __init__(
        self,
        gateway: NoiseGateway,
        waits: Waits | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._gateway = gateway
        self._waits = waits or Waits()
        self._sleep = sleep
        self._clock = clock

    async def generate(self, turn: Turn) -> Generated:
        if turn.files or turn.kind is MediaKind.VIDEO or turn.chat is ChatChoice.NEW:
            raise invalid_input.not_sent(
                "attached files, video and --chat new need --transport browser"
            )
        chat = turn.chat if isinstance(turn.chat, ConversationId) else None
        before = await self._gateway.transcript(chat, _PAGE)
        if unfinished(before.messages, datetime.now(UTC)):
            raise busy.not_sent(
                "the newest prompt in this chat has no file yet, so a late file could "
                "be taken for this one; nothing was sent"
            )
        node = str(uuid.uuid5(uuid.NAMESPACE_URL, await self._gateway.account_key()))
        connection = await self._gateway.connect()
        async with connection:  # open until the end, as the page keeps it
            until = self._clock() + turn.deadline_s
            accepted = await self._send(connection, turn.prompt, node, chat)
            link = await self._await_file(accepted, turn.kind, chat, until)
            return Generated(await self._download(link, turn.kind), chat)

    async def _send(
        self,
        connection: HatchConnection,
        prompt: str,
        node: str,
        chat: ConversationId | None,
    ) -> str:
        """Send once, and return the id Muse gave the prompt."""
        body: dict[str, object] = {
            "items": [{"type": "text", "text": prompt}],
            "node_id": node,
            "capabilities": [],  # what the page can draw; a command draws nothing
        }
        if chat is not None:
            body["session_id"] = chat.value
        try:
            async with asyncio.timeout(self._waits.accept):
                async with aclosing(
                    follow(connection, ROUTES["stream"], body)
                ) as lines:
                    async for line in lines:
                        if accepted := _accepted_id(line):
                            return accepted
        except TimeoutError:
            pass
        except MuseProblem as error:
            raise submit_unconfirmed(error.problem.detail) from error
        raise submit_unconfirmed("Muse did not name the prompt it accepted")

    async def _await_file(
        self,
        accepted: str,
        kind: MediaKind,
        chat: ConversationId | None,
        until: float,
    ) -> MediaLink:
        seen: tuple[Message, ...] = ()
        since = self._clock()
        while self._clock() < until:
            await self._sleep(self._waits.poll)
            try:
                page = await self._gateway.transcript(chat, _PAGE)
            except MuseProblem:  # a read: the next one may work, until the deadline
                continue
            answers = answers_to(page.messages, accepted)
            if link := result_of(answers, kind):
                return link
            if answers != seen:
                seen, since = answers, self._clock()
            elif answers and self._clock() - since >= self._waits.quiet(kind):
                raise no_media(without_links(answers[-1].text)[:200])
        raise generation_timeout(f"no {kind} file before the deadline")

    async def _download(self, link: MediaLink, kind: MediaKind) -> bytes:
        ref = WorkspaceFile(WorkspacePath.parse(link.source))
        try:
            return await self._gateway.read_bytes(ref, MAX_BYTES[kind])
        except MuseProblem as error:
            raise capture_failed(f"the {kind} could not be read") from error


def _accepted_id(line: dict[str, object]) -> str | None:
    """The prompt's id in one line of the reply, as the page reads it."""
    inner = line.get("result")
    fields = inner if isinstance(inner, dict) else line
    for key in ("reply_to_message_id", "message_id"):
        value = fields.get(key)
        if isinstance(value, str) and value:
            return value
    return None
