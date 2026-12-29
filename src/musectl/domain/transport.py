"""Capability data for choosing an available engine."""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from musectl.domain.problem import invalid_input


class Engine(StrEnum):
    NOISE = "noise"
    BROWSER = "browser"


class Transport(StrEnum):
    AUTO = "auto"
    NOISE = "noise"
    BROWSER = "browser"


class Capability(StrEnum):
    SESSION_STATUS = "session-status"
    LIST_CONVERSATIONS = "list-conversations"
    READ_TRANSCRIPT = "read-transcript"
    DELETE_CONVERSATION = "delete-conversation"
    SEARCH_CONVERSATIONS = "search-conversations"
    SYNC_CONVERSATION = "sync-conversation"
    LIST_LIBRARY = "list-library"
    READ_FEED = "read-feed"
    LIST_VOICES = "list-voices"
    FETCH_LIBRARY_ITEM = "fetch-library-item"
    LIST_FOLDER = "list-folder"
    READ_FILE = "read-file"
    ACCOUNT_ITEMS = "account-items"
    WRITE_WORKSPACE = "write-workspace"
    GENERATE_AUDIO = "generate-audio"
    GENERATE_IMAGE = "generate-image"
    GENERATE_VIDEO = "generate-video"
    SEND_MESSAGE = "send-message"
    READ_USAGE = "read-usage"
    READ_SETTINGS = "read-settings"
    CHANGE_SETTINGS = "change-settings"
    SIGN_IN = "sign-in"


CAPABILITY_TABLE: Mapping[Capability, tuple[Engine, ...]] = MappingProxyType(
    {
        Capability.SESSION_STATUS: (Engine.NOISE, Engine.BROWSER),
        **{
            c: (Engine.NOISE,)
            for c in (
                Capability.LIST_CONVERSATIONS,
                Capability.READ_TRANSCRIPT,
                Capability.DELETE_CONVERSATION,
                Capability.SEARCH_CONVERSATIONS,
                Capability.SYNC_CONVERSATION,
                Capability.LIST_LIBRARY,
                Capability.READ_FEED,
                Capability.LIST_VOICES,
                Capability.FETCH_LIBRARY_ITEM,
                Capability.LIST_FOLDER,
                Capability.READ_FILE,
                Capability.ACCOUNT_ITEMS,
            )
        },
        # The browser stays first: Noise is used only when it is asked for.
        Capability.GENERATE_AUDIO: (Engine.BROWSER, Engine.NOISE),
        Capability.GENERATE_IMAGE: (Engine.BROWSER, Engine.NOISE),
        Capability.GENERATE_VIDEO: (Engine.BROWSER, Engine.NOISE),
        Capability.WRITE_WORKSPACE: (),
        **{
            c: (Engine.BROWSER,)
            for c in (
                Capability.SEND_MESSAGE,
                Capability.READ_USAGE,
                Capability.READ_SETTINGS,
                Capability.CHANGE_SETTINGS,
                Capability.SIGN_IN,
            )
        },
    }
)
# Not ``rate-limited``: a limit ends the command, it is not gone around.
FALLBACK_SLUGS = frozenset({"network", "protocol-changed"})


def engines_for(
    capability: Capability, transport: Transport, *, source: str | None = None
) -> tuple[Engine, ...]:
    """The engines that can run ``capability``; ``source`` names where the transport came from."""
    row = CAPABILITY_TABLE[capability]
    if transport == Transport.AUTO:
        if not row:
            raise invalid_input("this command does not support an available transport")
        return row
    engine = Engine(transport.value)
    if engine not in row:
        raise invalid_input(
            f"this command does not support {source or '--transport ' + transport.value}"
        )
    return (engine,)
