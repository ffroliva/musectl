import asyncio
from functools import wraps

import pytest

from musectl.application.routing import run_with_fallback
from musectl.domain.problem import (
    MuseProblem,
    NotSent,
    busy,
    interrupted,
    invalid_input,
    network,
    not_logged_in,
    protocol_changed,
    rate_limited,
)
from musectl.domain.transport import Capability, Engine, Transport


def async_test(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))

    return run


@async_test
async def test_auto_falls_back_only_before_dispatch():
    seen = []
    warnings = []

    async def attempt(engine):
        seen.append(engine)
        if engine == Engine.NOISE:
            raise network.not_sent("down")
        return "ok"

    assert (
        await run_with_fallback(
            Capability.SESSION_STATUS, Transport.AUTO, attempt, warnings.append
        )
        == "ok"
    )
    assert seen == [Engine.NOISE, Engine.BROWSER]


@pytest.mark.parametrize(
    "kind", [busy, invalid_input, interrupted, not_logged_in, rate_limited]
)
@async_test
async def test_fallback_only_for_network_and_protocol_changed(kind):
    calls = []

    async def attempt(engine):
        calls.append(engine)
        raise kind.not_sent("x")

    with pytest.raises(NotSent):
        await run_with_fallback(
            Capability.SESSION_STATUS, Transport.AUTO, attempt, lambda _: None
        )
    assert calls == [Engine.NOISE]


@async_test
async def test_protocol_changed_can_fall_back():
    calls = []

    async def attempt(engine):
        calls.append(engine)
        if engine == Engine.NOISE:
            raise protocol_changed.not_sent("x")
        return 1

    assert (
        await run_with_fallback(
            Capability.SESSION_STATUS, Transport.AUTO, attempt, lambda _: None
        )
        == 1
    )
    assert calls == [Engine.NOISE, Engine.BROWSER]


@async_test
async def test_forced_noise_never_falls_back():
    calls = []

    async def attempt(engine):
        calls.append(engine)
        raise network.not_sent("x")

    with pytest.raises(NotSent):
        await run_with_fallback(
            Capability.SESSION_STATUS, Transport.NOISE, attempt, lambda _: None
        )
    assert calls == [Engine.NOISE]


@async_test
async def test_forced_browser_never_touches_noise():
    seen = []

    async def attempt(engine):
        seen.append(engine)
        return engine

    assert (
        await run_with_fallback(
            Capability.SESSION_STATUS, Transport.BROWSER, attempt, lambda _: None
        )
        == Engine.BROWSER
    )
    assert seen == [Engine.BROWSER]


@async_test
async def test_forced_engine_without_capability_is_invalid_input():
    async def attempt(_):
        pytest.fail("attempt called")

    with pytest.raises(MuseProblem):
        await run_with_fallback(
            Capability.READ_FILE, Transport.BROWSER, attempt, lambda _: None
        )


@async_test
async def test_empty_engine_list_is_rejected(monkeypatch):
    from musectl.application import routing

    monkeypatch.setattr(routing, "engines_for", lambda *_: ())

    async def attempt(_):
        pytest.fail("attempt called")

    with pytest.raises(AssertionError, match="engine list is empty"):
        await run_with_fallback(
            Capability.SESSION_STATUS, Transport.AUTO, attempt, lambda _: None
        )


@async_test
async def test_cancelled_error_propagates():
    async def attempt(_):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await run_with_fallback(
            Capability.SESSION_STATUS, Transport.AUTO, attempt, lambda _: None
        )


@async_test
async def test_warn_called_once():
    warnings = []

    async def attempt(engine):
        if engine == Engine.NOISE:
            raise network.not_sent("HTTP status 502 from Muse at /v1/noise")
        return 1

    await run_with_fallback(
        Capability.SESSION_STATUS, Transport.AUTO, attempt, warnings.append
    )
    detail = "HTTP status 502 from Muse at /v1/noise"
    assert warnings == [
        f"noise transport unavailable (network: {detail}); using the browser"
    ]
