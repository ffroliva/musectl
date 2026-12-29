"""Deleting one side chat: at most one request, and only the list read afterwards decides."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from musectl.application.ports import CachePort, ConversationPort, Lock
from musectl.domain.conversation import ConversationId, ConversationSummary, DeleteReply
from musectl.domain.problem import (
    MuseProblem,
    NotSent,
    busy,
    invalid_input,
    not_found,
    write_unconfirmed,
)


class LocalCopy(StrEnum):
    REMOVED = "removed"
    NONE = "none"
    REMAINS = "remains"


@dataclass(frozen=True)
class Deletion:
    deleted: bool  # False when Muse did not list the chat and only the local copy went
    local_copy: LocalCopy


@dataclass(frozen=True)
class _Listing:
    account: str
    main: ConversationId
    chat: ConversationSummary | None


async def delete_conversation(
    port: ConversationPort,
    cache: CachePort,
    chat: ConversationId,
    *,
    confirm: Callable[[ConversationSummary], None],
    confirm_copy: Callable[[], None],
    lock: Callable[[], Lock],
) -> Deletion:
    """Delete ``chat`` in Muse and locally; the ``confirm`` calls raise to refuse.

    Nobody is asked while the lock is held, so an open question blocks no generation. What
    was true before the question is checked again under the lock.
    """
    asked = await _read(port, chat)
    if chat == asked.main:
        raise invalid_input("the main chat cannot be deleted")
    if asked.chat is None:
        if not cache.holds(asked.account, chat):
            raise not_found("Muse lists no chat with this id")
        confirm_copy()
        cache.forget(asked.account, chat, asked.main)
        return Deletion(False, LocalCopy.REMOVED)
    confirm(asked.chat)
    with lock():
        if await _read(port, chat) != asked:
            raise invalid_input(
                "the chat or the account changed while the question was open; "
                "nothing was deleted; run the command again"
            )
        await _delete(port, asked, chat)
        return Deletion(True, _forget(cache, asked, chat))


async def _read(port: ConversationPort, chat: ConversationId) -> _Listing:
    rows = await port.all_conversations()
    main = next(row.summary.id for row in rows if row.primary)
    assert main is not None  # noqa: S101  a listed chat has an id
    found = next((row.summary for row in rows if row.summary.id == chat), None)
    return _Listing(await port.account_key(), main, found)


async def _delete(
    port: ConversationPort, asked: _Listing, chat: ConversationId
) -> None:
    """Send the deletion once; return only when the next list proves it."""
    reply, failure = None, ""
    try:
        reply = await port.delete_conversation(chat)
    except NotSent:
        raise
    except MuseProblem as error:
        failure = f"; the request ended with: {error.problem.detail}"
    try:
        after = await _read(port, chat)
    except MuseProblem as error:
        raise write_unconfirmed(
            f"the chat list could not be read back: {error.problem.detail}{failure}"
        ) from error
    if after.chat is not None:
        if reply is DeleteReply.CONFLICT:
            raise busy("Muse is still answering in this chat; it was not deleted")
        raise write_unconfirmed(f"Muse still lists the chat{failure}")
    if (after.account, after.main) != (asked.account, asked.main):
        raise write_unconfirmed("the account or its main chat changed meanwhile")
    if reply in (DeleteReply.CONFLICT, DeleteReply.REFUSED):
        raise write_unconfirmed("Muse refused, but no longer lists the chat")


def _forget(cache: CachePort, asked: _Listing, chat: ConversationId) -> LocalCopy:
    """Muse has deleted the chat, so no failure here may look like a failed deletion."""
    try:
        if not cache.holds(asked.account, chat):
            return LocalCopy.NONE
        cache.forget(asked.account, chat, asked.main)
    except (MuseProblem, OSError):
        return LocalCopy.REMAINS
    return LocalCopy.REMOVED
