"""Sends one prompt over the Noise connection and waits for its file."""

from __future__ import annotations

import asyncio
import shlex
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from datetime import UTC, datetime

from musectl.adapters.noise.connection import HatchConnection
from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.generation._match import (
    answers_to,
    before,
    owes_a_file,
    result_of,
)
from musectl.adapters.noise.rpc import ROUTES, follow
from musectl.domain.conversation import (
    ChatChoice,
    ConversationId,
    MediaLink,
    Message,
    name_chat,
)
from musectl.domain.history import NOTHING_SENT
from musectl.domain.library import WorkspaceFile, WorkspacePath
from musectl.domain.links import without_links
from musectl.domain.media import MAX_BYTES, Generated, MediaKind, Turn
from musectl.domain.problem import (
    MuseProblem,
    NotSent,
    ambiguous_result,
    busy,
    capture_failed,
    generation_timeout,
    invalid_input,
    no_media,
    submit_unconfirmed,
)

_PAGE = 100  # messages per history read; more than 25 minutes of prompts
_ACCEPT_S = 30.0  # until Muse names the accepted prompt
_POLL_S = 3.0
_REPEATED = {"network", "protocol-changed"}  # a later read may work
_QUIET_S = 180.0  # a text-only answer unchanged this long is final
_DOWNLOAD_S = 60.0  # at least this long to read a finished file


class NoiseGenerator:
    """``MediaGeneratorPort`` over Noise, for prompts without attached files.

    The prompt is sent once. After that only reads are made, and only reads are repeated.
    """

    def __init__(
        self,
        gateway: NoiseGateway,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._gateway = gateway
        self._sleep = sleep
        self._clock = clock

    async def generate(self, turn: Turn) -> Generated:
        if turn.files or turn.chat is ChatChoice.NEW:
            raise invalid_input.not_sent(
                "attached files and --chat new need --transport browser"
            )
        chat = turn.chat if isinstance(turn.chat, ConversationId) else None
        page = await self._gateway.transcript(chat, _PAGE)
        if owes_a_file(page.messages, datetime.now(UTC), turn.kind):
            reason = "no file yet"
            if turn.kind is MediaKind.VIDEO:
                reason = "no finished image or single clip yet"
            raise busy.not_sent(
                f"a prompt of the last 25 minutes in this chat has {reason}, so a "
                "late file could be taken for this one; nothing was sent; "
                "use --transport browser or a side chat (--chat ID)"
            )
        node = str(uuid.uuid5(uuid.NAMESPACE_URL, await self._gateway.account_key()))
        connection = await self._gateway.connect()
        async with connection:  # open until the end, as the page keeps it
            until = self._clock() + turn.deadline_s
            try:
                accepted = await self._send(connection, turn.prompt, node, chat)
                if turn.kind is MediaKind.VIDEO and any(
                    message.id == accepted for message in page.messages
                ):
                    raise ambiguous_result(
                        "Muse named an earlier message after the prompt was sent"
                    )
                link = await self._await_file(accepted, turn.kind, chat, until)
                return Generated(await self._download(link, turn.kind, until), chat)
            except MuseProblem as error:
                name_chat(error, turn.chat, chat)
                raise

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
            async with asyncio.timeout(_ACCEPT_S):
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

        async def look() -> MediaLink | None:
            nonlocal seen, since
            messages = (await self._gateway.transcript(chat, _PAGE)).messages
            answers = answers_to(messages, accepted, video=kind is MediaKind.VIDEO)
            if link := result_of(answers, kind):
                if owes_a_file(before(messages, accepted), datetime.now(UTC), kind):
                    raise ambiguous_result(
                        "another prompt was sent to this chat at the same time"
                    )
                return link
            if kind is MediaKind.VIDEO:
                # Neither text nor an image ends the wait for a video.
                return None
            if answers != seen:
                seen, since = answers, self._clock()
            said = next((m.text for m in reversed(answers) if m.text.strip()), "")
            if said and self._clock() - since >= _QUIET_S:
                raise no_media(without_links(said)[:200])
            return None

        missing = f"no {kind} file"
        if kind is MediaKind.VIDEO:
            missing = (
                "the prompt was sent, check the chat before retrying. No video file"
            )
        return await self._read_until(until, look, missing)

    async def _download(self, link: MediaLink, kind: MediaKind, until: float) -> bytes:
        ref = WorkspaceFile(WorkspacePath.parse(link.source))
        until = max(until, self._clock() + _DOWNLOAD_S)
        try:
            return await self._read_until(
                until,
                lambda: self._gateway.read_bytes(ref, MAX_BYTES[kind]),
                "not read",
            )
        except MuseProblem as error:
            raise capture_failed(
                f"the {kind} is ready but could not be read; "
                f"fetch it with: musectl files get {shlex.quote(ref.path.text)}"
            ) from error

    async def _read_until[T](
        self, until: float, read: Callable[[], Awaitable[T | None]], missing: str
    ) -> T:
        """Repeat ``read`` over one connection, opened again when it breaks.

        The prompt is out, so no problem that means "nothing was sent" may leave here.
        """
        failed = ""
        while self._clock() < until:
            try:
                async with self._gateway.session():
                    while self._clock() < until:
                        found = await read()
                        failed = ""
                        if found is not None:
                            return found
                        await self._sleep(_POLL_S)
            except MuseProblem as error:
                failed = _post_send_failure(error, missing)
            await self._sleep(_POLL_S)
        raise generation_timeout(f"{missing} before the deadline{failed}")


def _post_send_failure(error: MuseProblem, missing: str) -> str:
    """Return a failure note if the read can repeat, else raise a post-send problem."""
    slug = error.problem.type.rsplit("#", 1)[-1]
    if slug in _REPEATED:
        return f"; the last read failed ({slug})"
    if slug in NOTHING_SENT:
        raise generation_timeout(
            f"{missing}: the prompt was sent, then reading stopped ({slug})"
        ) from error
    if isinstance(error, NotSent):
        raise MuseProblem(error.problem) from error
    raise error


def _accepted_id(line: dict[str, object]) -> str | None:
    """The prompt's id in one line of the reply, as the page reads it."""
    inner = line.get("result")
    fields = inner if isinstance(inner, dict) else line
    for key in ("reply_to_message_id", "message_id"):
        value = fields.get(key)
        if isinstance(value, str) and value:
            return value
    return None
