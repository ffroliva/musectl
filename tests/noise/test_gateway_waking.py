"""The WebSocket upgrade is tried again while the personal VM may still be waking."""

from __future__ import annotations

import asyncio
import json

import pytest

from musectl.adapters.noise import gateway as gateway_module
from musectl.adapters.noise.bootstrap import bootstrap
from musectl.adapters.noise.connection import HatchConnection
from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.pacer import Pacer
from musectl.domain.problem import MuseProblem, NotSent
from tests.noise.test_bootstrap import (
    VALID_ADMISSION,
    VALID_NOTARY,
    VALID_VIEWER_ID,
    FakeHttp,
)
from tests.pacing import FakeClock, clocked_pacer, quiet_pacer

_WAKE = "/api/hatch/vm/wake"
_SESSIONS = ("GET", "/api/session/list")
_EMPTY = b'{"ok":true,"result":{"sessions":[]}}'


def _refuse_sockets(monkeypatch) -> None:
    """Fail the next dials as a closed port does, without the wait Windows adds."""

    async def refuse(*_args, **_options):
        raise ConnectionRefusedError

    monkeypatch.setattr(asyncio.BaseEventLoop, "create_connection", refuse)


class _Waking:
    """A gateway whose upgrades are answered with ``statuses`` in turn; None connects."""

    def __init__(
        self, fake_hatch, *statuses: int | None, pacer: Pacer | None = None
    ) -> None:
        fake_hatch.reset()  # one fake serves the whole module
        fake_hatch.routes[_SESSIONS] = lambda _: (200, _EMPTY)
        self.fake_hatch = fake_hatch
        self.statuses = statuses
        self.http = FakeHttp()
        self.dials = 0
        self.received_at_dial: list[int] = []
        self.admissions: list[str] = []
        self.gateway = NoiseGateway(
            "cookies", self._boot, self._dial, pacer=pacer or quiet_pacer()
        )

    @property
    def wakes(self) -> int:
        return sum(path == _WAKE for path, _ in self.http.post_calls)

    async def _boot(self, _cookies):
        token = {"token": f"{VALID_ADMISSION}-{self.http.page_calls + 1}"}
        self.http._posts["/api/hatch/token"] = (200, token)
        return await bootstrap(self.http)

    async def _dial(self, params, *, flow, locale, endpoint):
        self.fake_hatch.upgrade_status = self.statuses[self.dials]
        self.dials += 1
        self.admissions.append(params["auth_token"].reveal())
        self.received_at_dial.append(len(self.fake_hatch.received))
        return await HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=self.fake_hatch.endpoint
        )

    def read(self) -> MuseProblem | None:
        """Read the chat list; the failure, or None when it succeeded."""
        try:
            asyncio.run(self.gateway.list_conversations(5))
        except MuseProblem as error:
            return error
        return None


@pytest.mark.parametrize("status", [502, 503, 504])
def test_a_refused_upgrade_wakes_once_more_and_connects(fake_hatch, status) -> None:
    waking = _Waking(fake_hatch, status, None)
    assert waking.read() is None
    assert (waking.dials, waking.wakes) == (2, 2)


def test_every_retry_wakes_and_gets_a_fresh_admission(fake_hatch) -> None:
    clock = FakeClock()
    waking = _Waking(fake_hatch, 502, 502, None, pacer=clocked_pacer(clock))
    assert waking.read() is None
    assert (waking.dials, waking.wakes) == (3, 3)
    assert waking.admissions == [f"{VALID_ADMISSION}-{n}" for n in (1, 2, 3)]
    assert clock.slept == [2.0, 3.0]


def test_no_request_is_dispatched_during_the_retries(fake_hatch) -> None:
    waking = _Waking(fake_hatch, 502, 502, None)
    waking.read()
    assert waking.received_at_dial == [0, 0, 0]
    assert len(fake_hatch.received) == 1


def test_three_refused_upgrades_stop_and_say_the_computer_may_be_waking(
    fake_hatch,
) -> None:
    waking = _Waking(fake_hatch, 502, 502, 502, None)
    error = waking.read()
    assert (waking.dials, waking.wakes) == (3, 3)
    assert isinstance(error, NotSent)
    assert error.problem.type.endswith("#network")
    assert "HTTP status 502" in error.problem.detail
    assert error.problem.detail.endswith("the Muse computer may still be waking")
    printed = json.dumps(error.problem.to_dict())
    secrets = (VALID_ADMISSION, VALID_NOTARY, VALID_VIEWER_ID, "Rejected", "127.0.0.1")
    assert [text for text in secrets if text in printed] == []
    assert fake_hatch.received == []
    assert waking.read() is None  # the pacer's turn was given back


@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_other_refusals_name_the_status_and_are_not_retried(fake_hatch, status) -> None:
    waking = _Waking(fake_hatch, status, None)
    error = waking.read()
    assert error is not None
    assert error.problem.detail.endswith(f"at /v1/noise: HTTP status {status}")
    assert (waking.dials, waking.wakes) == (1, 1)


def test_a_refusal_of_another_kind_ends_the_retries(fake_hatch) -> None:
    waking = _Waking(fake_hatch, 502, 401, None)
    error = waking.read()
    assert (waking.dials, waking.wakes) == (2, 2)
    assert error is not None
    assert error.problem.type.endswith("#not-logged-in")


@pytest.mark.parametrize("later", ["wake", "timeout", "socket"])
def test_a_later_failure_still_names_the_refused_status(
    fake_hatch, monkeypatch, later
) -> None:
    waking = _Waking(fake_hatch, 502, None)

    async def dial(params, *, flow, locale, endpoint):
        if waking.dials == 0:
            if later == "wake":
                waking.http._posts[_WAKE] = (500, None)
            return await waking._dial(
                params, flow=flow, locale=locale, endpoint=endpoint
            )
        waking.dials += 1
        if later == "socket":
            _refuse_sockets(monkeypatch)
        return await HatchConnection.open(
            params,
            flow=flow,
            endpoint=fake_hatch.endpoint,
            timeout_s=0 if later == "timeout" else 15,
        )

    monkeypatch.setattr(waking.gateway, "_open_connection", dial)
    error = waking.read()
    assert isinstance(error, NotSent)
    assert error.problem.detail.startswith(
        {
            "wake": f"HTTP status 500 from Muse at {_WAKE}",
            "timeout": "timeout while communicating with Muse at /v1/noise",
            "socket": "unreachable while communicating with Muse at /v1/noise",
        }[later]
    )
    assert error.problem.detail.endswith(
        "; an earlier attempt was refused with HTTP status 502"
    )
    assert waking.dials == (1 if later == "wake" else 2)


def test_the_time_limit_ends_a_retry_that_hangs(fake_hatch, monkeypatch) -> None:
    monkeypatch.setattr(gateway_module, "_UPGRADE_LIMIT_S", 0)
    waking = _Waking(fake_hatch, 502)

    async def boot_then_hang(_cookies):
        if waking.dials:
            await asyncio.Event().wait()
        return await bootstrap(waking.http)

    monkeypatch.setattr(waking.gateway, "_bootstrap_factory", boot_then_hang)
    error = waking.read()
    assert waking.dials == 1
    assert error is not None
    assert "HTTP status 502 (attempts: 1)" in error.problem.detail


def test_the_time_limit_does_not_cut_an_attempt_that_has_started(
    fake_hatch, monkeypatch
) -> None:
    monkeypatch.setattr(gateway_module, "_UPGRADE_LIMIT_S", 0.5)
    waking = _Waking(fake_hatch, 502, None)

    async def slow_second_dial(params, **options):
        if waking.dials:
            await asyncio.sleep(0.8)
        return await waking._dial(params, **options)

    monkeypatch.setattr(waking.gateway, "_open_connection", slow_second_dial)
    assert waking.read() is None
    assert waking.dials == 2


@pytest.mark.parametrize("stopped_by", ["cancel", "timeout"])
@pytest.mark.parametrize("hangs_in", ["wake", "pause", "upgrade"])
def test_a_stopped_caller_stops_the_retries_at_once(
    fake_hatch, monkeypatch, stopped_by, hangs_in
) -> None:
    waking = _Waking(fake_hatch, 502, 502, 502)
    first_boot, first_dial = waking._boot, waking._dial

    async def run() -> tuple[str, bool]:
        hanging = asyncio.Event()

        async def hang() -> None:
            hanging.set()
            await asyncio.Event().wait()

        async def boot(cookies):
            if waking.dials and hangs_in == "wake":
                await hang()
            return await first_boot(cookies)

        async def sleep(_seconds: float) -> None:
            if hangs_in == "pause":
                await hang()

        async def dial(params, **options):
            if waking.dials and hangs_in == "upgrade":
                await hang()
            return await first_dial(params, **options)

        pacer = Pacer(min_gap_s=0, jitter_s=0, sleep=sleep)
        gateway = NoiseGateway("cookies", boot, dial, pacer=pacer)

        async def caller() -> None:
            async with asyncio.timeout(None) as limit:
                limits.append(limit)
                await gateway.list_conversations(5)

        limits: list[asyncio.Timeout] = []
        task = asyncio.create_task(caller())
        reached = asyncio.create_task(hanging.wait())
        await asyncio.wait({task, reached}, return_when=asyncio.FIRST_COMPLETED)
        reached.cancel()
        if hanging.is_set():
            if stopped_by == "cancel":
                task.cancel()
            else:
                limits[0].reschedule(0)
        try:
            await task
        except (asyncio.CancelledError, TimeoutError, MuseProblem) as error:
            return type(error).__name__, pacer._lock.locked()
        return "nothing", pacer._lock.locked()

    expected = "CancelledError" if stopped_by == "cancel" else "TimeoutError"
    assert asyncio.run(run()) == (expected, False)
    assert waking.dials == 1


@pytest.mark.parametrize("failure", ["handshake", "timeout", "socket"])
def test_a_failure_without_a_status_is_not_retried(
    fake_hatch, monkeypatch, failure
) -> None:
    waking = _Waking(fake_hatch, None, None)
    fake_hatch.malformed_handshake = failure == "handshake"
    if failure == "socket":
        _refuse_sockets(monkeypatch)
    dials: list[int] = []

    async def dial(params, *, flow, locale, endpoint):
        dials.append(1)
        return await HatchConnection.open(
            params,
            flow=flow,
            endpoint=fake_hatch.endpoint,
            timeout_s=0 if failure == "timeout" else 15,
        )

    monkeypatch.setattr(waking.gateway, "_open_connection", dial)
    assert isinstance(waking.read(), NotSent)
    assert (len(dials), waking.wakes) == (1, 1)
