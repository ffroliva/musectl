"""The configurator: the one module that builds adapters and hands them to the core.

``cli`` and ``mcp`` never import ``musectl.adapters``; they take every adapter from
here, either through :class:`Deps` or through the functions below. Each function
imports its adapter when it is called, so parsing a command and ``docs`` load no
browser or session adapter.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from musectl.application.ports import (
    CachePort,
    ConversationPort,
    FeedPort,
    FolderPort,
    History,
    LibraryPort,
    Lock,
    MuseGateway,
    Output,
    SessionPort,
    VoicePort,
    VoiceStorePort,
)

if TYPE_CHECKING:
    from musectl.adapters.noise.pacer import Pacer
    from musectl.adapters.sqlite.conversations import CacheStore
    from musectl.adapters.telemetry_sqlite import SqliteTelemetry
    from musectl.domain.telemetry import TelemetryEvent


@dataclass(frozen=True)
class Deps:
    gateway: MuseGateway
    lock: Callable[[], Lock]
    history: History
    # The Noise-transport ports; ``None`` where that transport is not wired in.
    conversations: ConversationPort | None = None
    session: SessionPort | None = None
    cache: Callable[[], CachePort] | None = None
    transport: str = "auto"
    transport_flag: str | None = (
        None  # only what --transport carried on the command line
    )
    feed: FeedPort | None = None
    library: LibraryPort | None = None
    folder: Callable[[Path, bool], FolderPort] | None = None
    # Paces every Noise request; the MCP server gives each tool call a new budget.
    pacer: Pacer | None = None
    voices: VoicePort | None = None
    voice_store: Callable[[], VoiceStorePort] | None = None


def default_deps() -> Deps:
    from musectl.adapters.lock import FileLock
    from musectl.adapters.muse_web import PlaywrightGateway
    from musectl.adapters.noise.gateway import NoiseGateway
    from musectl.adapters.noise.pacer import Pacer
    from musectl.adapters.output import FolderOutput
    from musectl.adapters.session_store import SessionStore

    root = home()  # fixed once, so session, history and cache share one home
    store = SessionStore(root)
    pacer = Pacer()
    noise = NoiseGateway(store.cookie_header, pacer=pacer)
    return Deps(
        PlaywrightGateway(store),
        lambda: FileLock(store.lock_path),
        history(root),
        conversations=noise,
        feed=noise,
        library=noise,
        folder=lambda path, overwrite: FolderOutput(path, overwrite),
        session=noise,
        cache=lambda: cache(root),
        pacer=pacer,
        voices=noise,
        voice_store=lambda: voice_store(root),
    )


def home() -> Path:
    """musectl's home folder: ``MUSECTL_HOME``, else ``~/.musectl``."""
    from musectl.adapters.session_store import default_home

    return default_home()


def history(root: Path | None = None) -> History:
    from musectl.adapters.history_sqlite import SqliteHistory, history_policy

    return SqliteHistory((root or home()) / "history.db", history_policy())


def cache(root: Path | None = None) -> CacheStore:
    from musectl.adapters.history_sqlite import history_policy
    from musectl.adapters.sqlite.conversations import CacheStore

    return CacheStore((root or home()) / "cache.db", history_policy())


def voice_store(root: Path | None = None) -> VoiceStorePort:
    from musectl.adapters.voice_store import JsonVoiceStore

    return JsonVoiceStore((root or home()) / "voices.json")


def file_output(
    out_file: Path | None, out_dir: Path | None, stem: str, suffix: str
) -> Output:
    from musectl.adapters.output import FileOutput

    return FileOutput(out_file, out_dir, stem, suffix)


def docs_pages() -> dict[str, str]:
    from musectl.adapters.docs_pages import read_pages

    return read_pages()


def config_store():  # unannotated: pyright infers the module and checks each call
    """The settings kept in ``.env`` files: read, set and unset."""
    from musectl.adapters import config_store

    return config_store


def resolve_setting(key: str) -> str | None:
    """A setting from the environment or a loaded ``.env``; ``None`` if unset."""
    from musectl.adapters.config_store import resolve

    return resolve(key)


def load_settings(env_file: str | None, *, check: bool) -> None:
    """Load the ``.env`` files; with ``check``, refuse a stored value that is invalid."""
    from musectl.adapters import dotenv_file

    dotenv_file.use(env_file)
    if check:
        from musectl.adapters.config_store import check_stored

        check_stored()


def read_local_settings() -> None:
    """Read the local ``.env``; a bad or missing file exits 2."""
    from musectl.adapters.dotenv_file import read_local

    read_local()


def trace_wire(sink: Callable[[str], None] | None) -> None:
    """Send each Noise frame summary to ``sink``; ``None`` stops tracing."""
    from musectl.adapters.noise import wire_trace

    wire_trace.use(sink)


def telemetry() -> SqliteTelemetry:
    from musectl.adapters.telemetry_sqlite import SqliteTelemetry

    return SqliteTelemetry(home())


def telemetry_upload():  # unannotated: pyright infers the module and checks each call
    """Upload consent and the weekly report."""
    from musectl.adapters import telemetry_upload

    return telemetry_upload


def record_telemetry(event: TelemetryEvent, *, after_command: bool) -> None:
    """Count one command; ``after_command`` also lets a due upload run."""
    from musectl.adapters import telemetry_upload
    from musectl.adapters.telemetry_sqlite import record_telemetry

    record_telemetry(event)
    if after_command:
        telemetry_upload.after_command()
