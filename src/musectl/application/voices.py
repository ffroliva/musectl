"""The voice catalog: read from the local copy, or refreshed from Muse with its changes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from musectl.application.ports import VoicePort, VoiceStorePort
from musectl.domain.voice import VoiceCatalog, VoiceChanges, compare


@dataclass(frozen=True)
class VoiceListing:
    catalog: VoiceCatalog
    refreshed: bool  # read from Muse by this call
    changes: VoiceChanges | None = None  # against the saved copy; None without one
    saved: bool = True  # False when a fresh reading could not be written


async def list_voices(
    live: Callable[[], VoicePort],
    store: VoiceStorePort,
    *,
    refresh: bool,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> VoiceListing:
    """The saved catalog; Muse's, saved, when ``refresh`` is set or nothing is saved yet.

    ``live`` is called only when Muse must be read, and refuses when it cannot be.
    """
    saved = store.load()
    if saved is not None and not refresh:
        return VoiceListing(saved, refreshed=False)
    catalog = VoiceCatalog(now(), await live().voices())
    stored = store.save(catalog)
    changes = compare(saved.voices, catalog.voices) if saved is not None else None
    return VoiceListing(catalog, refreshed=True, changes=changes, saved=stored)
