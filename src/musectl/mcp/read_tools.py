"""The tools that spend no quota; each returns its command's ``--json`` object."""

from __future__ import annotations

from argparse import Namespace
from typing import Any

from mcp.server import MCPServer
from mcp.types import CallToolResult

from musectl.cli import (
    Deps,
    Result,
    auth,
    conversations,
    credits,
    docs,
    feed,
    files,
    history,
    library,
    search,
    voice_list,
)
from musectl.domain.problem import invalid_input, no_media
from musectl.mcp.result import answer
from musectl.mcp.server import CONTENT_WARNING, OptionalText


def _history(
    deps: Deps, limit: int, failed_only: bool, run_id: int | None, withhold: bool
) -> Result:
    if run_id is None:
        result = history.list_runs(deps.history, limit, failed_only)
    else:
        result = history.show_run(deps.history, run_id)
    return _without_replies(result) if withhold else result


def _without_replies(result: Result) -> Result:
    """``result`` of a history read, without the replies kept as a ``no-media`` detail."""
    data: Any = result.data
    for row in data.get("runs", ()):
        if row["problem_type"] == no_media.slug:
            row["detail"] = None
    problem = data.get("problem")
    if problem and problem["type"].endswith(f"#{no_media.slug}"):
        problem["detail"] = None
    return result


def register(server: MCPServer, deps: Deps, *, withhold_replies: bool = False) -> None:
    """Add the read-only tools to ``server``."""

    @server.tool(
        name="musectl_get_credits",
        description=(
            "Muse plan, weekly usage percentage, reset time and additional tokens. Spends "
            "no quota. Same object as `musectl credits --json`."
        ),
    )
    async def musectl_get_credits() -> CallToolResult:
        return await answer(
            lambda: credits._credits(Namespace(), deps), tool="musectl_get_credits"
        )

    @server.tool(
        name="musectl_auth_status",
        description=(
            "Check that the saved Muse session still opens the chat. Spends no quota. "
            "Fails with not-logged-in when it does not; signing in needs a person "
            "running `musectl auth login`. Same object as `musectl auth status --json`."
        ),
    )
    async def musectl_auth_status() -> CallToolResult:
        return await answer(
            lambda: auth._status(Namespace(), deps), tool="musectl_auth_status"
        )

    @server.tool(
        name="musectl_list_voices",
        description=(
            "Muse's voice catalog: id, name, gender, accent, tone and description; pass "
            "the name as a voice. Spends no quota. Reads the saved copy; the first call and "
            "`refresh` read muse.ai with the saved session, and `refresh` reports added, "
            "removed and changed voices. "
            "Same object as `musectl voice list [--gender G] [--accent A] [--tone T] "
            "[--search WORDS] [--limit N] [--refresh] --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_list_voices(
        gender: OptionalText = None,
        accent: OptionalText = None,
        tone: OptionalText = None,
        search: OptionalText = None,
        limit: int = 50,
        refresh: bool = False,
    ) -> CallToolResult:
        args = Namespace(
            gender=gender,
            accent=accent,
            tone=tone,
            search=search,
            limit=limit,
            refresh=refresh,
        )
        return await answer(
            lambda: voice_list._list(args, deps), tool="musectl_list_voices"
        )

    @server.tool(
        name="musectl_docs",
        description=(
            "The musectl documentation, offline. No argument lists the topics; `topic` "
            "prints one page; `search` prints the lines holding every word of it. Same "
            "object as `musectl docs [TOPIC | --search TERM] --json`."
        ),
    )
    async def musectl_docs(
        topic: OptionalText = None, search: OptionalText = None
    ) -> CallToolResult:
        def work() -> Result:
            if topic is not None and search is not None:
                raise invalid_input("give topic or search, not both")
            return docs._docs(Namespace(topic=topic, search=search))

        return await answer(work, tool="musectl_docs")

    @server.tool(
        name="musectl_history",
        description=(
            "Recent generation runs on this computer, newest first: status, command, "
            "file and problem. Offline. Same object as "
            "`musectl history list [--limit N] [--failed] --json`. With `run_id`, the full "
            "record of that run instead, as `musectl history show ID --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_history(
        limit: int = 20, failed_only: bool = False, run_id: int | None = None
    ) -> CallToolResult:
        return await answer(
            lambda: _history(deps, limit, failed_only, run_id, withhold_replies),
            tool="musectl_history",
        )

    @server.tool(
        name="musectl_list_conversations",
        description=(
            "The account's Muse conversations, main chat first. Spends no quota. With "
            "`cached` reads only the local copy, with no network. Same object as "
            "`musectl chat list [--limit N] [--cached] --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_list_conversations(
        limit: int = 20, cached: bool = False
    ) -> CallToolResult:
        return await answer(
            lambda: conversations._list(Namespace(limit=limit, cached=cached), deps),
            tool="musectl_list_conversations",
        )

    @server.tool(
        name="musectl_show_transcript",
        description=(
            "The latest messages of a Muse conversation (the main chat when "
            "`conversation` is omitted) and how far they are read. Spends no quota. "
            "Same object as `musectl chat show [ID] [--limit N] [--cached] --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_show_transcript(
        conversation: OptionalText = None, limit: int = 20, cached: bool = False
    ) -> CallToolResult:
        return await answer(
            lambda: conversations._show(
                Namespace(id=conversation, limit=limit, cached=cached), deps
            ),
            tool="musectl_show_transcript",
        )

    _register_search(server, deps)
    _register_feed_tool(server)
    _register_library_tools(server, deps)
    _register_chat_media_tool(server, deps)


def _register_chat_media_tool(server: MCPServer, deps: Deps) -> None:
    @server.tool(
        name="musectl_list_chat_media",
        description=(
            "List media references in a conversation without downloading. Same JSON as `musectl chat media --list --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_list_chat_media(
        chat: OptionalText = None,
        since: OptionalText = None,
        type: list[str] | None = None,
        ext: list[str] | None = None,
    ) -> CallToolResult:
        return await answer(
            lambda: conversations._media(
                Namespace(
                    id=chat,
                    since=since,
                    type=type or [],
                    ext=ext or [],
                    out=None,
                    list=True,
                    cached=False,
                    overwrite=False,
                ),
                deps,
            ),
            tool="musectl_list_chat_media",
        )


def _register_library_tools(server: MCPServer, deps: Deps) -> None:
    @server.tool(
        name="musectl_list_library",
        description=(
            "List Muse library items by view and extension. Read-only; same JSON as `musectl library list --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_list_library(
        view: str = "images", ext: list[str] | None = None, limit: int = 20
    ) -> CallToolResult:
        return await answer(
            lambda: library._list(
                Namespace(view=view, ext=ext or [], limit=limit), deps
            ),
            tool="musectl_list_library",
        )

    @server.tool(
        name="musectl_list_files",
        description=(
            "List files in a Muse workspace folder. Read-only; same JSON as `musectl files ls --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_list_files(path: str = "") -> CallToolResult:
        return await answer(
            lambda: files._list(Namespace(path=path), deps),
            tool="musectl_list_files",
        )


def _register_search(server: MCPServer, deps: Deps) -> None:
    @server.tool(
        name="musectl_search",
        description=(
            "Cached messages holding every word of `text`, best match first, with the "
            "matched words in [brackets]; `chat` is a conversation id or main. Offline: "
            "reads only the local cache filled by `musectl chat sync`. Same object as "
            "`musectl search TEXT [--chat ID|main] [--limit N] --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_search(
        text: str, chat: OptionalText = None, limit: int = 20
    ) -> CallToolResult:
        return await answer(
            lambda: search._search(
                Namespace(text=text, chat=chat, limit=limit, live=False), deps
            ),
            tool="musectl_search",
        )


def _register_feed_tool(server: MCPServer) -> None:
    @server.tool(
        name="musectl_show_feed",
        description=(
            "Cached Muse Feed items, newest first. Offline. Same objects as `musectl feed show --json`."
            f" {CONTENT_WARNING}"
        ),
    )
    async def musectl_show_feed(
        since: OptionalText = None, limit: int = 20
    ) -> CallToolResult:
        return await answer(
            lambda: feed._show(
                Namespace(since=since, limit=limit, json=True, out_file=None)
            ),
            tool="musectl_show_feed",
        )
