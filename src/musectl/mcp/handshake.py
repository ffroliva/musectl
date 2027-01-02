"""Serve a client that opens with ``initialize`` and then names its protocol version on each request.

Claude Desktop does that. The SDK reads the version key as the sign of the 2026-07-28 protocol,
which has no ``initialize``, and refuses every such request on a connection that opened with one.
Without the key it serves them, in the protocol that ``initialize`` agreed on.

shortcut: remove this module when the SDK serves such a client itself.
"""

from __future__ import annotations

from types import TracebackType
from typing import TYPE_CHECKING, Any, Self

from mcp.shared.message import SessionMessage
from mcp.types import PROTOCOL_VERSION_META_KEY, JSONRPCRequest

if TYPE_CHECKING:
    from mcp.shared._stream_protocols import ReadStream


class HandshakeReader:
    """The server's read stream, without that key on a connection that opened with a handshake."""

    def __init__(self, inner: ReadStream[SessionMessage | Exception]) -> None:
        self._inner = inner
        self._handshake: bool | None = None  # decided by the first request

    @property
    def last_context(self) -> Any:
        """The SDK reads the sender's context of each message here."""
        return getattr(self._inner, "last_context", None)

    async def receive(self) -> SessionMessage | Exception:
        return self._served(await self._inner.receive())

    async def __anext__(self) -> SessionMessage | Exception:
        return self._served(await self._inner.__anext__())

    def _served(self, item: SessionMessage | Exception) -> SessionMessage | Exception:
        if isinstance(item, SessionMessage) and isinstance(
            item.message, JSONRPCRequest
        ):
            self._drop_version(item.message)
        return item

    def _drop_version(self, request: JSONRPCRequest) -> None:
        meta = (request.params or {}).get("_meta")
        if not isinstance(meta, dict):
            meta = {}
        if self._handshake is None:  # the SDK's own rule
            versioned = PROTOCOL_VERSION_META_KEY in meta
            self._handshake = request.method == "initialize" or not versioned
        if self._handshake:
            meta.pop(PROTOCOL_VERSION_META_KEY, None)

    async def aclose(self) -> None:
        await self._inner.aclose()

    def __aiter__(self) -> Self:
        return self

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.aclose()
