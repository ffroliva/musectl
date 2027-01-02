"""``HandshakeReader`` in front of the real SDK server, for each way a client can open."""

from __future__ import annotations

import asyncio
from copy import copy
from typing import Any

import anyio
import pytest
from mcp.server import MCPServer
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCNotification, JSONRPCRequest

from musectl.mcp.handshake import HandshakeReader

_VERSION = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "musectl-tests", "version": "0"},
    "io.modelcontextprotocol/clientCapabilities": {},
}


def _request(number: int, method: str, meta: Any, **params: Any) -> SessionMessage:
    if meta is not None:
        params["_meta"] = copy(meta)  # the reader changes it
    return SessionMessage(
        JSONRPCRequest(jsonrpc="2.0", id=number, method=method, params=params)
    )


def _handshake(meta: Any = None) -> list[SessionMessage]:
    client = {"name": "musectl-tests", "version": "0"}
    return [
        _request(
            1,
            "initialize",
            meta,
            protocolVersion="2025-06-18",
            capabilities={},
            clientInfo=client,
        ),
        SessionMessage(
            JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized")
        ),
    ]


async def _converse(messages: list[SessionMessage]) -> dict[Any, Any]:
    """Send each message after the reply to the one before; every reply by its id."""
    server = MCPServer("musectl-tests")._lowlevel_server
    to_server, read = anyio.create_memory_object_stream[SessionMessage | Exception]()
    write, from_server = anyio.create_memory_object_stream[SessionMessage]()
    replies: dict[Any, Any] = {}
    options = server.create_initialization_options()
    with anyio.fail_after(10):
        async with anyio.create_task_group() as tasks, to_server, from_server:
            tasks.start_soon(server.run, HandshakeReader(read), write, options)
            for message in messages:
                await to_server.send(message)
                if isinstance(message.message, JSONRPCRequest):
                    reply: Any = (await from_server.receive()).message
                    replies[reply.id] = reply
            await to_server.aclose()  # the server ends when its client leaves
    return replies


@pytest.mark.parametrize(
    "opening",
    [
        _handshake(),
        _handshake(_VERSION),
        [_request(0, "ping", None), *_handshake()],
        [],
    ],
    ids=["handshake", "handshake-with-version", "ping-first", "no-handshake"],
)
def test_requests_that_name_the_protocol_version_are_served(
    opening: list[SessionMessage],
) -> None:
    listings = [_request(number, "tools/list", _VERSION) for number in (2, 3)]
    replies = asyncio.run(_converse([*opening, *listings]))
    for number in (2, 3):
        assert hasattr(replies[number], "result"), replies[number]


def test_a_malformed_meta_does_not_end_the_connection() -> None:
    messages = [
        *_handshake(),
        _request(2, "tools/list", 5),
        _request(3, "tools/list", _VERSION),
    ]
    replies = asyncio.run(_converse(messages))
    assert hasattr(replies[3], "result"), replies[3]
