from __future__ import annotations

import asyncio
import threading

import pytest

from tests.noise.fake_hatch import FakeHatch


@pytest.fixture(scope="module")
def fake_hatch():
    fake = FakeHatch()
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()

    asyncio.run_coroutine_threadsafe(fake.start(), loop).result(timeout=5)
    yield fake
    asyncio.run_coroutine_threadsafe(fake.close(), loop).result(timeout=5)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)
    loop.close()


@pytest.fixture(autouse=True)
def reset_fake(request):
    if request.node.module.__name__.endswith(
        ("test_connection", "test_gateway", "test_rpc")
    ):
        request.getfixturevalue("fake_hatch").reset()
