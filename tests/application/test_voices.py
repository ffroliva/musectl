import asyncio
from datetime import UTC, datetime

import pytest

from musectl.application.voices import list_voices
from musectl.domain.problem import MuseProblem, invalid_input
from musectl.domain.voice import Voice, VoiceCatalog

ARIA = Voice("avocado_v2:a", "Aria", "Feminine", "British", "Warm", "bright")
HELIO = Voice("avocado_v2:h", "Helio", "Masculine", "American", "Dramatic", "deep")
WHEN = datetime(2026, 12, 16, tzinfo=UTC)


class Port:
    def __init__(self, *voices: Voice) -> None:
        self.catalog, self.calls = voices, 0

    async def voices(self):
        self.calls += 1
        return self.catalog


class Store:
    def __init__(self, saved: VoiceCatalog | None = None) -> None:
        self.saved = saved

    def load(self):
        return self.saved

    def save(self, catalog) -> bool:
        self.saved = catalog
        return True


def go(port, store, refresh=False):
    def live():
        if port is None:
            raise invalid_input("needs the Noise transport")
        return port

    return asyncio.run(list_voices(live, store, refresh=refresh, now=lambda: WHEN))


def test_the_first_reading_asks_muse_and_saves_it():
    port, store = Port(ARIA), Store()

    listing = go(port, store)

    assert (port.calls, listing.refreshed, listing.changes) == (1, True, None)
    assert store.saved == VoiceCatalog(WHEN, (ARIA,))


def test_a_saved_catalog_is_read_without_asking_muse():
    port, store = Port(ARIA), Store(VoiceCatalog(WHEN, (HELIO,)))

    listing = go(port, store)

    assert (port.calls, listing.refreshed) == (0, False)
    assert listing.catalog.voices == (HELIO,)


def test_refresh_reads_muse_and_reports_what_changed():
    port, store = Port(ARIA, HELIO), Store(VoiceCatalog(WHEN, (HELIO,)))

    listing = go(port, store, refresh=True)

    assert port.calls == 1
    assert listing.changes is not None
    assert listing.changes.added == (ARIA,)
    assert store.saved is not None
    assert store.saved.voices == (ARIA, HELIO)


def test_without_noise_and_nothing_saved_it_is_refused():
    empty = Store()
    with pytest.raises(MuseProblem) as raised:
        go(None, empty)
    assert raised.value.problem.exit_code == 2


def test_without_noise_a_saved_catalog_still_reads():
    assert go(None, Store(VoiceCatalog(WHEN, (ARIA,)))).catalog.voices == (ARIA,)


def test_a_catalog_that_cannot_be_saved_is_still_returned():
    class Full(Store):
        def save(self, catalog) -> bool:
            return False

    listing = go(Port(ARIA), Full())

    assert listing.catalog.voices == (ARIA,)
    assert listing.saved is False
