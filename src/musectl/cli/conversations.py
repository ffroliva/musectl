"""``musectl chat list|show|sync``: read the account's conversations."""

from __future__ import annotations

import argparse
from datetime import datetime
from typing import Literal

from musectl.application import conversations as use_cases
from musectl.application.ports import CachePort, ConversationPort
from musectl.cli import Deps, Result, transport_source
from musectl.domain.conversation import (
    ConversationId,
    ConversationRow,
    Cursor,
    Message,
)
from musectl.domain.problem import invalid_input
from musectl.domain.transport import Capability, Transport, engines_for

_NEEDS_NOISE = "chat commands need the Noise transport"
_LIST_DEFAULT = 20
_SHOW_DEFAULT = 20
_SYNC_ALL_DEFAULT = 100
_BEFORE_LIST = "Stopped before the chat list was read; run the command again."
_STOPPED = (
    "Stopped early to stay within the request limit; run the command again to continue."
)
_Via = Literal["noise", "cache"]


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``chat`` group."""
    chat = sub.add_parser("chat", help="read the account's conversations")
    commands = chat.add_subparsers(dest="chat_command", required=True)

    listing = commands.add_parser("list", help="list conversations")
    listing.add_argument(
        "--limit",
        type=int,
        default=_LIST_DEFAULT,
        help=f"maximum conversations, 1 to {use_cases.LIST_MAX} (default: {_LIST_DEFAULT})",
    )
    _cached(listing)
    listing.set_defaults(handler=_list)

    show = commands.add_parser(
        "show", help="show the latest messages of a conversation"
    )
    _target(show)
    show.add_argument(
        "--limit",
        type=int,
        default=_SHOW_DEFAULT,
        help=f"maximum messages, 1 to {use_cases.SHOW_MAX} (default: {_SHOW_DEFAULT})",
    )
    _cached(show)
    show.set_defaults(handler=_show)

    sync = commands.add_parser(
        "sync", help="copy a conversation, or every conversation, into the local cache"
    )
    which = sync.add_mutually_exclusive_group()
    _target(which)
    which.add_argument(
        "--all",
        action="store_true",
        help="sync every conversation changed since its last sync",
    )
    sync.add_argument(
        "--max-chats",
        type=int,
        metavar="N",
        help=f"with --all: most conversations to sync, 1 to {use_cases.SYNC_ALL_MAX} "
        f"(default: {_SYNC_ALL_DEFAULT})",
    )
    sync.add_argument(
        "--from-beginning",
        action="store_true",
        help="also mark cached messages Muse no longer returns as removed",
    )
    sync.add_argument("--json", action="store_true", help="print JSON")
    sync.set_defaults(handler=_sync)


def _target(parser: argparse.ArgumentParser | argparse._MutuallyExclusiveGroup) -> None:
    parser.add_argument(
        "id", nargs="?", help="conversation id (default: the main chat)"
    )


def _cached(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--cached",
        action="store_true",
        help="read only the local cache, with no network",
    )
    parser.add_argument("--json", action="store_true", help="print JSON")


def _conversation(args: argparse.Namespace) -> ConversationId | None:
    return None if args.id is None else ConversationId.parse(args.id)


def _port(deps: Deps, capability: Capability) -> ConversationPort:
    # Refuses a browser transport.
    engines_for(capability, Transport(deps.transport), source=transport_source(deps))
    if deps.conversations is None:
        raise invalid_input(_NEEDS_NOISE)
    return deps.conversations


def _cache(deps: Deps, *, required: bool) -> CachePort | None:
    if deps.cache is None:
        if required:
            raise invalid_input("the local cache is not available")
        return None
    return deps.cache()


def _offline_cache(
    args: argparse.Namespace, deps: Deps, what: str = "--cached"
) -> CachePort:
    if getattr(args, "transport", None) not in (None, Transport.AUTO):
        raise invalid_input(f"{what} cannot be combined with --transport")
    cache = _cache(deps, required=True)
    assert cache is not None  # noqa: S101 - required above
    return cache


def _safe(text: str | None, longest: int = 500) -> str:
    # Server text: the terminal must not act on escape sequences inside it.
    from musectl.adapters.noise.terminal import terminal_safe

    return terminal_safe((text or "").replace("\n", " "), longest, True)


def _date(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _row_data(row: ConversationRow) -> dict[str, object]:
    item = row.summary
    return {
        "id": item.id.value if item.id else None,
        "title": item.title,
        "updated_at": _date(item.updated_at),
        "primary": row.primary,
        "pinned": row.pinned,
        "unread": row.unread,
    }


def _row_text(row: ConversationRow) -> str:
    item = row.summary
    parts = [item.id.value if item.id else "main", _date(item.updated_at) or "-"]
    if row.primary:
        parts.append("primary")
    if row.pinned:
        parts.append("pinned")
    if row.unread:
        parts.append(f"{row.unread} unread")
    parts.append(_safe(item.title, 200))
    return " ".join(parts)


def _listing(rows: list[ConversationRow], transport: _Via) -> Result:
    text = "\n".join(map(_row_text, rows)) or "No conversations."
    data: dict[str, object] = {"conversations": [_row_data(r) for r in rows]}
    return Result(data, text, transport=transport)


async def _list(args: argparse.Namespace, deps: Deps) -> Result:
    if args.cached:
        return _listing(
            use_cases.cached_conversations(_offline_cache(args, deps), args.limit),
            "cache",
        )
    port = _port(deps, Capability.LIST_CONVERSATIONS)
    rows = await use_cases.list_conversations(
        port, _cache(deps, required=False), args.limit
    )
    return _listing(rows, "noise")


def _cursor_data(cursor: Cursor) -> dict[str, object]:
    return {
        "chat_event_seq": cursor.event_seq,
        "last_message_id": cursor.last_message_id,
    }


def _message_data(message: Message) -> dict[str, object]:
    return {
        "id": message.id,
        "role": message.role.value,
        "text": message.text,
        "created_at": _date(message.created_at),
        "complete": message.complete,
        "media": [{"kind": m.kind, "source": m.source} for m in message.media],
    }


def _message_text(message: Message) -> str:
    parts = [
        _safe(message.id, 200),
        message.role.value,
        _date(message.created_at) or "-",
    ]
    if not message.complete:
        parts.append("(incomplete)")
    parts.append(_safe(message.text))
    parts += [f"[{_safe(m.kind, 20)}]" for m in message.media]
    return " ".join(parts)


def _shown(shown: use_cases.Shown, transport: _Via) -> Result:
    transcript = shown.transcript
    conversation = transcript.conversation
    text = "\n".join(map(_message_text, transcript.messages)) or "No messages."
    data: dict[str, object] = {
        "conversation": conversation.value if conversation else None,
        "messages": [_message_data(m) for m in transcript.messages],
        "cursor": _cursor_data(shown.cursor),
    }
    return Result(data, text, transport=transport)


async def _show(args: argparse.Namespace, deps: Deps) -> Result:
    conversation = _conversation(args)
    if args.cached:
        cache = _offline_cache(args, deps)
        return _shown(
            use_cases.cached_transcript(cache, conversation, args.limit), "cache"
        )
    port = _port(deps, Capability.READ_TRANSCRIPT)
    shown = await use_cases.show_transcript(
        port, _cache(deps, required=False), conversation, args.limit
    )
    return _shown(shown, "noise")


async def _sync(args: argparse.Namespace, deps: Deps) -> Result:
    if args.all:
        return await _sync_all(args, deps)
    if args.max_chats is not None:
        raise invalid_input("--max-chats needs --all")
    conversation = _conversation(args)
    port = _port(deps, Capability.SYNC_CONVERSATION)
    cache = _cache(deps, required=True)
    assert cache is not None  # noqa: S101 - required above
    done = await use_cases.sync_conversation(
        port, cache, conversation, args.from_beginning
    )
    data: dict[str, object] = {
        "conversation": conversation.value if conversation else None,
        "messages_saved": done.messages_saved,
        "removed": done.removed,
        "cursor": _cursor_data(done.cursor),
    }
    text = (
        f"{done.messages_saved} messages saved, {done.removed} removed; "
        f"read up to event {done.cursor.event_seq}."
    )
    return Result(data, text, transport="noise")


async def _sync_all(args: argparse.Namespace, deps: Deps) -> Result:
    if args.from_beginning:
        raise invalid_input("--from-beginning cannot be combined with --all")
    max_chats = _SYNC_ALL_DEFAULT if args.max_chats is None else args.max_chats
    port = _port(deps, Capability.SYNC_CONVERSATION)
    cache = _cache(deps, required=True)
    assert cache is not None  # noqa: S101 - required above
    done = await use_cases.sync_all(port, cache, max_chats)
    data: dict[str, object] = {
        "synced": done.synced,
        "unchanged": done.unchanged,
        "failed": done.failed,
        "remaining": done.remaining,
        "messages_saved": done.messages_saved,
        "stopped": done.stopped,
    }
    text = (
        _BEFORE_LIST
        if done.remaining is None
        else (
            f"{done.synced} chats synced, {done.unchanged} unchanged, "
            f"{done.failed} failed, {done.remaining} left; "
            f"{done.messages_saved} messages saved."
        )
    )
    if done.problem is not None:
        data["error"] = done.problem.to_dict()
        text += f" Stopped: {done.problem.title}: {done.problem.detail}"
        return Result(data, text, done.problem.exit_code, transport="noise")
    if done.stopped and done.remaining is not None:
        text += f" {_STOPPED}"
    return Result(data, text, transport="noise")
