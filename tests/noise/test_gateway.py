from __future__ import annotations

import asyncio
import json

import pytest

from musectl.adapters.noise.bootstrap import HatchBootstrap
from musectl.adapters.noise.connection import HatchConnection
from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.secret import Secret
from musectl.adapters.noise.wire import Header
from musectl.domain.conversation import ConversationId
from musectl.domain.problem import MuseProblem
from musectl.domain.search import SearchQuery
from tests.pacing import quiet_pacer


def test_gateway_reads_sessions_and_transcript(fake_hatch) -> None:
    sid = "session-1"
    fake_hatch.routes[("GET", "/api/session/list")] = lambda _: (
        200,
        json.dumps(
            {
                "ok": True,
                "result": {
                    "sessions": [
                        {
                            "session_id": sid,
                            "title": "Main",
                            "is_primary": True,
                            "is_thread": False,
                            "archived": False,
                            "pinned": False,
                            "unread_count": 0,
                        }
                    ]
                },
            }
        ).encode(),
    )
    fake_hatch.routes[
        (
            "GET",
            "/chat/history?limit=5&max_bytes=4000000&transcript_mode=messages&session_id=session-1",
        )
    ] = lambda _: (
        200,
        b'{"ok":true,"result":{"has_more":false,"transcript_revision":"r1","chat_events":[{"message_id":"m1","role":"assistant","display_text":"hello","display_text_ready":true,"payload":{"chat_event_seq":7}}]}}',
    )

    async def bootstrap_factory(_):
        return HatchBootstrap(
            Secret("vm"),
            Secret(fake_hatch.url),
            Secret("admission"),
            None,
            "en-US",
            "account",
        )

    async def open_connection(params, *, flow, locale, endpoint):
        from musectl.adapters.noise.connection import HatchConnection

        return await HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake_hatch.endpoint
        )

    gateway = NoiseGateway(
        "cookies", bootstrap_factory, open_connection, pacer=quiet_pacer()
    )
    rows = asyncio.run(gateway.list_conversations(20))
    transcript = asyncio.run(gateway.transcript(ConversationId(sid), 5))
    assert rows[0].summary.title == "Main"
    assert transcript.messages[0].text == "hello"
    assert any(
        h.key.lower() == "accept-encoding" and h.value == "identity"
        for h in fake_hatch.received[0].headers
    )


def test_gateway_rejects_encoded_reply(fake_hatch) -> None:
    from musectl.adapters.noise.connection import HatchConnection

    fake_hatch.routes[("POST", "/api/ping")] = lambda _: (
        200,
        (Header("Content-Encoding", "gzip"),),
        b'{"ok":true}',
    )

    async def boot(_):
        return HatchBootstrap(
            Secret("vm"),
            Secret(fake_hatch.url),
            Secret("admission"),
            None,
            "en-US",
            "account",
        )

    gateway = NoiseGateway(
        "cookies",
        boot,
        lambda params, *, flow, locale, endpoint: HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake_hatch.endpoint
        ),
        pacer=quiet_pacer(),
    )
    check_session_arg = gateway.check_session()
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(check_session_arg)
    assert raised.value.problem.type.endswith("#protocol-changed")


def test_gateway_maps_expired_session_and_preserves_other_failures(fake_hatch) -> None:
    from musectl.adapters.noise.connection import HatchConnection

    async def boot(_):
        return HatchBootstrap(
            Secret("vm"),
            Secret(fake_hatch.url),
            Secret("admission"),
            None,
            "en-US",
            "account",
        )

    gateway = NoiseGateway(
        "cookies",
        boot,
        lambda params, *, flow, locale, endpoint: HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake_hatch.endpoint
        ),
        pacer=quiet_pacer(),
    )
    fake_hatch.routes[("POST", "/api/ping")] = lambda _: (401, b"{}")
    assert asyncio.run(gateway.check_session()) is False
    fake_hatch.routes[("POST", "/api/ping")] = lambda _: (400, b"{}")
    check_session_arg = gateway.check_session()
    with pytest.raises(MuseProblem):
        asyncio.run(check_session_arg)


def test_gateway_keeps_long_messages_whole_and_strips_control_codes(fake_hatch) -> None:
    text = "a" * 20_000 + "\x1b[31m!"
    event = {
        "message_id": "m1",
        "role": "assistant",
        "display_text": text,
        "display_text_ready": True,
        "payload": {"chat_event_seq": 1},
    }
    body = {
        "ok": True,
        "result": {
            "has_more": False,
            "transcript_revision": "r",
            "chat_events": [event],
        },
    }
    fake_hatch.routes[
        ("GET", "/chat/history?limit=5&max_bytes=4000000&transcript_mode=messages")
    ] = lambda _: (200, json.dumps(body).encode())

    async def boot(_):
        return HatchBootstrap(
            Secret("vm"), Secret(fake_hatch.url), Secret("a"), None, "en-US", "acct"
        )

    async def open_connection(params, *, flow, locale, endpoint):
        from musectl.adapters.noise.connection import HatchConnection

        return await HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake_hatch.endpoint
        )

    gateway = NoiseGateway("cookies", boot, open_connection, pacer=quiet_pacer())
    transcript = asyncio.run(gateway.transcript(None, 5))
    assert transcript.messages[0].text == "a" * 20_000 + "!"


def test_gateway_connects_to_the_fixed_hatch_endpoint() -> None:
    from musectl.adapters.noise.connection import Endpoint

    seen = []

    async def boot(_):
        per_vm = "wss://0a1b2c3d-0000-1111-2222-333344445555.metaaivm.com"
        return HatchBootstrap(
            Secret("vm"), Secret(per_vm), Secret("a"), None, "en-US", "acct"
        )

    async def open_connection(params, *, flow, locale, endpoint):
        seen.append(endpoint)
        raise RuntimeError("stop before any network")

    gateway = NoiseGateway("cookies", boot, open_connection, pacer=quiet_pacer())
    check_session_arg = gateway.check_session()
    with pytest.raises(RuntimeError):
        asyncio.run(check_session_arg)
    assert seen == [Endpoint()]


def test_gateway_bootstraps_once_for_a_read_and_its_account_key(fake_hatch) -> None:
    fake_hatch.routes[("GET", "/api/session/list")] = lambda _: (
        200,
        b'{"ok":true,"result":{"sessions":[]}}',
    )
    boots = []

    async def bootstrap_factory(_):
        boots.append(1)
        return HatchBootstrap(
            Secret("vm"),
            Secret(fake_hatch.url),
            Secret("admission"),
            None,
            "en-US",
            f"account-{len(boots)}",
        )

    async def open_connection(params, *, flow, locale, endpoint):
        from musectl.adapters.noise.connection import HatchConnection

        return await HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake_hatch.endpoint
        )

    async def read_then_key() -> str:
        gateway = NoiseGateway(
            "cookies", bootstrap_factory, open_connection, pacer=quiet_pacer()
        )
        await gateway.list_conversations(5)
        return await gateway.account_key()

    assert asyncio.run(read_then_key()) == "account-1"
    assert boots == [1]


def _counting_gateway(fake_hatch, pacer, opened: list[object] | None = None):
    """A gateway on the fake Hatch; ``opened`` collects each connection's flow."""
    from musectl.adapters.noise.connection import HatchConnection

    async def boot(_):
        return HatchBootstrap(
            Secret("vm"), Secret(fake_hatch.url), Secret("a"), None, "en-US", "acct"
        )

    async def open_connection(params, *, flow, locale, endpoint):
        if opened is not None:
            opened.append(flow)
        return await HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake_hatch.endpoint
        )

    return NoiseGateway("cookies", boot, open_connection, pacer=pacer)


_SESSIONS = ("GET", "/api/session/list")
_EMPTY = b'{"ok":true,"result":{"sessions":[]}}'


def _replies(fake_hatch, key, *statuses: int) -> list[int]:
    """Answer ``key`` with ``statuses`` in turn (the last repeats); returns the send log."""
    sent: list[int] = []

    def reply(_):
        status = statuses[min(len(sent), len(statuses) - 1)]
        sent.append(status)
        return status, _EMPTY if status == 200 else b"{}"

    fake_hatch.routes[key] = reply
    return sent


def test_503_retries_with_backoff_then_network(fake_hatch) -> None:
    from tests.pacing import FakeClock, clocked_pacer

    clock = FakeClock()
    sent = _replies(fake_hatch, _SESSIONS, 503)
    gateway = _counting_gateway(fake_hatch, clocked_pacer(clock))
    pending = gateway.list_conversations(5)
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert raised.value.problem.type.endswith("#network")
    assert len(sent) == 4
    assert clock.slept == [pytest.approx(d) for d in (2.0, 5.0, 15.0)]


@pytest.mark.parametrize("statuses", [(429,), (503, 429)])
def test_a_429_read_ends_as_rate_limited_without_a_further_request(
    fake_hatch, statuses
) -> None:
    from musectl.domain.problem import NotSent

    sent = _replies(fake_hatch, _SESSIONS, *statuses)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    pending = gateway.list_conversations(5)
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert sent == list(statuses)
    assert raised.value.problem.type.endswith("#rate-limited")
    assert not isinstance(raised.value, NotSent)  # no other engine may take over


def test_a_429_read_makes_the_next_request_wait(fake_hatch) -> None:
    from tests.pacing import FakeClock, clocked_pacer

    clock = FakeClock()
    sent = _replies(fake_hatch, _SESSIONS, 429, 200)
    gateway = _counting_gateway(fake_hatch, clocked_pacer(clock))
    pending = gateway.list_conversations(5)
    with pytest.raises(MuseProblem):
        asyncio.run(pending)
    assert clock.slept == []
    assert asyncio.run(gateway.list_conversations(5)) == []
    assert sent == [429, 200]
    assert clock.slept == [pytest.approx(2.0)]


@pytest.mark.parametrize("refused", ["bootstrap", "upgrade", "read"])
def test_auth_status_does_not_open_the_browser_after_a_429(
    fake_hatch, monkeypatch, capsys, refused
) -> None:
    from contextlib import nullcontext

    from musectl.cli import Deps, run
    from musectl.domain.problem import rate_limited
    from tests.conftest import FakeGateway
    from tests.memory_history import MemoryHistory

    async def refused_boot(_):
        raise rate_limited.not_sent("HTTP status 429 from Muse at /")

    browser_calls: list[str] = []

    class Browser(FakeGateway):
        async def check_session(self) -> bool:
            browser_calls.append("check_session")
            return True

    pings = _replies(fake_hatch, ("POST", "/api/ping"), 429)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    if refused == "bootstrap":
        monkeypatch.setattr(gateway, "_bootstrap_factory", refused_boot)
    if refused == "upgrade":
        monkeypatch.setattr(fake_hatch, "upgrade_status", 429)
    deps = Deps(Browser(), nullcontext, MemoryHistory(), session=gateway)
    code = run(["--transport", "auto", "auth", "status", "--json"], deps)
    captured = capsys.readouterr()
    assert (code, browser_calls) == (42, [])
    assert json.loads(captured.out)["error"]["type"].endswith("#rate-limited")
    assert captured.err == ""
    assert len(pings) == (1 if refused == "read" else 0)


def test_503_retries_run_out_into_the_browser_fallback(fake_hatch) -> None:
    from musectl.domain.problem import NotSent

    _replies(fake_hatch, _SESSIONS, 503)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    pending = gateway.list_conversations(5)
    with pytest.raises(NotSent):
        asyncio.run(pending)


def test_503_then_200_returns_the_body(fake_hatch) -> None:
    sent = _replies(fake_hatch, _SESSIONS, 503, 200)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    assert asyncio.run(gateway.list_conversations(5)) == []
    assert sent == [503, 200]


def test_409_is_busy_without_retry(fake_hatch) -> None:
    sent = _replies(fake_hatch, _SESSIONS, 409)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    pending = gateway.list_conversations(5)
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert raised.value.problem.type.endswith("#busy")
    assert sent == [409]


def test_a_rate_limited_write_is_not_retried(fake_hatch) -> None:
    sent = _replies(fake_hatch, ("POST", "/fs/write"), 429)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    pending = gateway._request("fs_write", {"path": "a"})
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert raised.value.problem.type.endswith("#write-unconfirmed")
    assert sent == [429]


def test_retries_consume_budget_and_obey_gap(fake_hatch) -> None:
    from tests.pacing import FakeClock, clocked_pacer

    clock = FakeClock()
    sent = _replies(fake_hatch, _SESSIONS, 503)
    pacer = clocked_pacer(clock, budget=2, backoff_s=(0.0, 0.0, 0.0))
    gateway = _counting_gateway(fake_hatch, pacer)
    pending = gateway.list_conversations(5)
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert raised.value.problem.detail.startswith("request budget of 2 used up")
    assert len(sent) == 2
    assert clock.slept == [pytest.approx(0.7)]


def test_session_reuses_one_connection_and_flow(fake_hatch) -> None:
    _replies(fake_hatch, _SESSIONS, 200)
    opened: list[object] = []
    gateway = _counting_gateway(fake_hatch, quiet_pacer(), opened)

    async def two_reads() -> None:
        async with gateway.session():
            await gateway.list_conversations(5)
            await gateway.list_conversations(5)

    asyncio.run(two_reads())
    assert len(opened) == 1


def test_session_refuses_a_non_read_route(fake_hatch) -> None:
    sent = _replies(fake_hatch, ("POST", "/fs/write"), 200)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def write() -> None:
        async with gateway.session():
            await gateway._request("fs_write", {"path": "a"})

    pending = write()
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert raised.value.problem.type.endswith("#unexpected")
    assert sent == []


def test_session_failure_is_not_notsent(fake_hatch) -> None:
    from musectl.domain.problem import NotSent

    _replies(fake_hatch, _SESSIONS, 502)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def read_in_session() -> None:
        async with gateway.session():
            await gateway.list_conversations(5)

    pending = read_in_session()
    with pytest.raises(MuseProblem) as inside:
        asyncio.run(pending)
    assert inside.value.problem.type.endswith("#network")
    assert not isinstance(inside.value, NotSent)
    pending = gateway.list_conversations(5)
    with pytest.raises(NotSent):  # outside a session the browser may take over
        asyncio.run(pending)


def test_request_bytes_returns_the_body_within_max_bytes(fake_hatch) -> None:
    fake_hatch.routes[("GET", "/fs/raw?path=a.png")] = lambda _: (200, b"\x89PNG")
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    assert asyncio.run(gateway._request_bytes("fs_raw", {"path": "a.png"}, 10)) == (
        b"\x89PNG"
    )
    too_small = gateway._request_bytes("fs_raw", {"path": "a.png"}, 2)
    with pytest.raises(MuseProblem):
        asyncio.run(too_small)


def test_a_task_outside_the_session_opens_its_own_connection(fake_hatch) -> None:
    _replies(fake_hatch, _SESSIONS, 200)
    opened: list[object] = []
    gateway = _counting_gateway(fake_hatch, quiet_pacer(), opened)

    async def overlap() -> None:
        inside = asyncio.Event()
        release = asyncio.Event()

        async def holder() -> None:
            async with gateway.session():
                inside.set()
                await release.wait()

        async def outsider() -> None:
            await inside.wait()
            await gateway.list_conversations(5)
            release.set()

        await asyncio.gather(holder(), outsider())

    asyncio.run(overlap())
    assert len(opened) == 2


def test_nested_sessions_restore_the_outer_connection(fake_hatch) -> None:
    _replies(fake_hatch, _SESSIONS, 200)
    opened: list[object] = []
    gateway = _counting_gateway(fake_hatch, quiet_pacer(), opened)

    async def nested() -> None:
        async with gateway.session():
            async with gateway.session():
                await gateway.list_conversations(5)
            await gateway.list_conversations(5)
        await gateway.list_conversations(5)

    asyncio.run(nested())
    assert len(opened) == 2


def test_a_rate_limited_bootstrap_makes_the_next_request_wait(fake_hatch) -> None:
    from musectl.adapters.noise.connection import HatchConnection
    from musectl.domain.problem import rate_limited
    from tests.pacing import FakeClock, clocked_pacer

    _replies(fake_hatch, _SESSIONS, 200)
    clock = FakeClock()
    boots: list[int] = []

    async def boot(_):
        boots.append(1)
        if len(boots) == 1:
            raise rate_limited.not_sent("HTTP status 429 from Muse at /")
        return HatchBootstrap(
            Secret("vm"), Secret(fake_hatch.url), Secret("a"), None, "en-US", "acct"
        )

    async def open_connection(params, *, flow, locale, endpoint):
        return await HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake_hatch.endpoint
        )

    gateway = NoiseGateway("cookies", boot, open_connection, pacer=clocked_pacer(clock))
    pending = gateway.list_conversations(5)
    with pytest.raises(MuseProblem):
        asyncio.run(pending)
    asyncio.run(gateway.list_conversations(5))
    assert clock.slept == [pytest.approx(2.0)]


def test_retries_outside_a_session_reuse_one_connection(fake_hatch) -> None:
    sent = _replies(fake_hatch, _SESSIONS, 503, 503, 200)
    opened: list[object] = []
    gateway = _counting_gateway(fake_hatch, quiet_pacer(), opened)
    assert asyncio.run(gateway.list_conversations(5)) == []
    assert sent == [503, 503, 200]
    assert len(opened) == 1


def test_a_session_refuses_a_write_without_waiting_or_spending(fake_hatch) -> None:
    _replies(fake_hatch, _SESSIONS, 200)
    gateway = _counting_gateway(fake_hatch, quiet_pacer(budget=1))

    async def write() -> None:
        async with gateway.session():  # opening takes the only unit of budget
            await gateway._request("fs_write", {"path": "a"})

    pending = write()
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert raised.value.problem.type.endswith("#unexpected")


def test_a_failed_read_in_a_session_is_one_request_failure(fake_hatch) -> None:
    from musectl.domain.problem import RequestFailed

    _replies(fake_hatch, _SESSIONS, 500)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def read_in_session() -> None:
        async with gateway.session():
            await gateway.list_conversations(5)

    pending = read_in_session()
    with pytest.raises(RequestFailed) as raised:
        asyncio.run(pending)
    assert raised.value.problem.type.endswith("#network")


def test_an_oversized_reply_leaves_the_session_usable(fake_hatch) -> None:
    fake_hatch.routes[("GET", "/fs/raw?path=big")] = lambda _: (200, b"x" * 200_000)
    _replies(fake_hatch, _SESSIONS, 200)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def big_then_small():
        async with gateway.session() as same:
            with pytest.raises(MuseProblem):
                await same._request_bytes("fs_raw", {"path": "big"}, 10)
            connection = same._session.get()
            assert connection is not None
            assert connection._streams == {}
            return await same.list_conversations(5)

    assert asyncio.run(big_then_small()) == []


def _three_chats(fake_hatch, history_status: int) -> list[int]:
    """Three chats listed; every history read answers ``history_status``."""
    sessions = [
        {
            "session_id": f"s-{i}",
            "title": f"Chat {i}",
            "is_primary": i == 1,
            "is_thread": False,
            "archived": False,
            "pinned": False,
            "unread_count": 0,
        }
        for i in (1, 2, 3)
    ]
    body = json.dumps({"ok": True, "result": {"sessions": sessions}}).encode()
    fake_hatch.routes[_SESSIONS] = lambda _: (200, body)
    sent: list[int] = []

    def reply(_):
        sent.append(history_status)
        return history_status, b"{}"

    query = "/chat/history?limit=500&max_bytes=4000000&transcript_mode=messages"
    for suffix in ("", "&session_id=s-2", "&session_id=s-3"):
        fake_hatch.routes[("GET", query + suffix)] = reply
    return sent


def test_an_outage_that_outlasts_the_retries_stops_sync_all(fake_hatch, tmp_path):
    from musectl.adapters.sqlite import CacheStore
    from musectl.application.conversations import sync_all

    sent = _three_chats(fake_hatch, 503)
    cache = CacheStore(tmp_path / "cache.db", "store")
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    done = asyncio.run(sync_all(gateway, cache, 100))
    assert (done.synced, done.failed, done.remaining, done.stopped) == (0, 0, 3, True)
    assert done.problem is not None
    assert done.problem.type.endswith("#network")
    assert len(sent) == 4  # the first chat's attempts, and no other chat's


def test_an_unreadable_reply_in_a_session_is_one_request_failure(fake_hatch) -> None:
    from musectl.domain.problem import RequestFailed

    fake_hatch.routes[_SESSIONS] = lambda _: (200, b"not json")
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def read_in_session() -> None:
        async with gateway.session():
            await gateway.list_conversations(5)

    pending = read_in_session()
    with pytest.raises(RequestFailed) as raised:
        asyncio.run(pending)
    assert raised.value.problem.type.endswith("#protocol-changed")


def test_a_broken_connection_is_not_one_request_failure(fake_hatch) -> None:
    from musectl.domain.problem import RequestFailed

    _replies(fake_hatch, _SESSIONS, 200)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def read_in_session() -> None:
        async with gateway.session():
            fake_hatch.corrupt_next = True
            await gateway.list_conversations(5)

    pending = read_in_session()
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert not isinstance(raised.value, RequestFailed)


def test_a_failed_send_in_a_session_is_not_one_request_failure(fake_hatch) -> None:
    from musectl.domain.problem import RequestFailed

    _replies(fake_hatch, _SESSIONS, 200)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def fail(_message):
        raise OSError("gone")

    async def read_in_session() -> None:
        async with gateway.session():
            connection = gateway._session.get()
            assert connection is not None
            connection._ws.send = fail
            await gateway.list_conversations(5)

    pending = read_in_session()
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(pending)
    assert not isinstance(raised.value, RequestFailed)


def test_gateway_reads_the_voice_catalog(fake_hatch) -> None:
    from musectl.adapters.noise.connection import HatchConnection

    fake_hatch.routes[("GET", "/api/voice/available-voices")] = lambda _: (
        200,
        json.dumps(
            {"ok": True, "result": {"voices": [{"id": "avocado_v2:a", "name": "Aria"}]}}
        ).encode(),
    )

    async def boot(_):
        return HatchBootstrap(
            Secret("vm"),
            Secret(fake_hatch.url),
            Secret("admission"),
            None,
            "en-US",
            "account",
        )

    gateway = NoiseGateway(
        "cookies",
        boot,
        lambda params, *, flow, locale, endpoint: HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake_hatch.endpoint
        ),
        pacer=quiet_pacer(),
    )
    (voice,) = asyncio.run(gateway.voices())
    assert (voice.id, voice.name, voice.gender) == ("avocado_v2:a", "Aria", "")


@pytest.mark.parametrize("name", ["stream", "fs_write"])
def test_read_json_refuses_a_route_that_is_not_a_read(fake_hatch, name: str) -> None:
    fake_hatch.reset()
    read = _counting_gateway(fake_hatch, quiet_pacer()).read_json(name, {})
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(read)
    assert raised.value.problem.type.endswith("#unexpected")
    assert fake_hatch.received == []


_PAUSE = ("POST", "/api/tasks/frost%20a/pause")


def _write(gateway, name: str = "task_change") -> None:
    asyncio.run(gateway.write(name, suffix="/frost%20a/pause"))


def _posted(fake_hatch) -> list[tuple[str, str, bytes]]:
    return [(r.verb, r.path, r.body) for r in fake_hatch.received]


@pytest.mark.parametrize("body", [b"{}", b"", b"not json", b"\xff"])
def test_a_write_is_one_empty_post_and_its_reply_is_not_read(fake_hatch, body) -> None:
    fake_hatch.routes[_PAUSE] = lambda _: (200, body)
    _write(_counting_gateway(fake_hatch, quiet_pacer()))
    assert _posted(fake_hatch) == [(*_PAUSE, b"")]


@pytest.mark.parametrize(
    ("reply", "slug"),
    [
        ((401, b"{}"), "write-unconfirmed"),
        ((404, b"{}"), "write-unconfirmed"),
        ((409, b"{}"), "write-unconfirmed"),
        ((429, b"{}"), "write-unconfirmed"),
        ((500, b"{}"), "write-unconfirmed"),
        ((503, b"{}"), "write-unconfirmed"),
        ((200, (Header("Content-Encoding", "gzip"),), b"x"), "protocol-changed"),
        ("closed", "write-unconfirmed"),
        ("reset", "write-unconfirmed"),
        ("corrupt", "write-unconfirmed"),
    ],
    ids=str,
)
def test_a_write_that_left_is_sent_once_and_never_called_not_sent(
    fake_hatch, reply, slug
) -> None:
    from musectl.domain.problem import NotSent

    if reply == "closed":
        fake_hatch.close_after_request = _PAUSE[1]
    elif reply == "reset":
        fake_hatch.reset_on = _PAUSE[1]
    elif reply == "corrupt":
        fake_hatch.corrupt_next = True
    else:
        fake_hatch.routes[_PAUSE] = lambda _: reply
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    with pytest.raises(MuseProblem) as raised:
        _write(gateway)
    assert raised.value.problem.type.endswith(f"#{slug}")
    assert not isinstance(raised.value, NotSent)
    assert _posted(fake_hatch) == [(*_PAUSE, b"")]


@pytest.mark.parametrize("failed", ["bootstrap", "upgrade", "handshake"])
def test_a_write_without_a_connection_is_not_sent(
    fake_hatch, monkeypatch, failed
) -> None:
    from musectl.domain.problem import NotSent, network

    async def no_boot(_):
        raise network.not_sent("unreachable while communicating with Muse at /")

    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    if failed == "bootstrap":
        monkeypatch.setattr(gateway, "_bootstrap_factory", no_boot)
    elif failed == "upgrade":
        fake_hatch.upgrade_status = 503
    else:
        fake_hatch.malformed_handshake = True
    with pytest.raises(NotSent):
        _write(gateway)
    assert fake_hatch.received == []


def test_a_write_inside_a_session_is_not_sent(fake_hatch) -> None:
    from musectl.domain.problem import NotSent

    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def write() -> None:
        async with gateway.session():
            await gateway.write("task_change", suffix="/frost%20a/pause")

    pending = write()
    with pytest.raises(NotSent) as raised:
        asyncio.run(pending)
    assert raised.value.problem.type.endswith("#unexpected")
    assert fake_hatch.received == []


def test_a_task_change_inside_a_session_is_never_called_unconfirmed(fake_hatch) -> None:
    from musectl.account import AccountReader, set_task_enabled
    from musectl.domain.problem import NotSent

    listed = b'{"ok":true,"result":{"schedules":[{"id":"frost a","enabled":true}]}}'
    fake_hatch.routes[("GET", "/tasks")] = lambda _: (200, listed)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def change() -> None:
        async with gateway.session():
            reader = AccountReader(gateway)
            await set_task_enabled(reader, "frost a", False, lambda _: None)

    pending = change()
    with pytest.raises(NotSent):
        asyncio.run(pending)
    assert [r.path for r in fake_hatch.received] == ["/tasks"]  # and no read-back


@pytest.mark.parametrize("name", ["tasks", "ping", "stream"])
def test_a_write_refuses_a_route_that_is_not_a_change(fake_hatch, name) -> None:
    opened: list[object] = []
    gateway = _counting_gateway(fake_hatch, quiet_pacer(), opened)
    with pytest.raises(MuseProblem) as raised:
        _write(gateway, name)
    assert raised.value.problem.type.endswith("#unexpected")
    assert opened == []


def _search_gateway(fake, reply: object) -> NoiseGateway:
    fake.routes[("GET", "/chat/search?query=red+fox&limit=2")] = lambda _: (
        200,
        json.dumps(reply).encode(),
    )

    async def boot(_):
        return HatchBootstrap(
            Secret("vm"), Secret(fake.url), Secret("a"), None, "en-US", "acct"
        )

    async def connect(params, *, flow, locale, endpoint):
        return await HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake.endpoint
        )

    return NoiseGateway("cookies", boot, connect, pacer=quiet_pacer())


def test_search_asks_muse_and_cleans_its_text(fake_hatch) -> None:
    hit = {
        "session": {"session_id": "s-1", "title": "Fo\x1b[31mxes"},
        "snippet": "a red\x1b[2J fox",
        "chat_event": {
            "message_id": "m7",
            "role": "user",
            "display_text": "a red fox",
            "occurred_at_ms": 1_760_000_000_000,
            "payload": {"chat_event_seq": 4},
        },
    }
    gateway = _search_gateway(fake_hatch, {"has_more": True, "hits": [hit] * 3})
    found = asyncio.run(gateway.search(SearchQuery.parse("red fox"), 2))
    assert [(h.conversation_id, h.message_id) for h in found] == [("s-1", "m7")] * 2
    assert "\x1b" not in found[0].snippet + (found[0].conversation_title or "")


@pytest.mark.parametrize("reply", [[], {}, {"hits": [1]}, {"hits": [{"session": {}}]}])
def test_an_unknown_search_reply_is_protocol_changed(fake_hatch, reply) -> None:
    gateway = _search_gateway(fake_hatch, reply)
    search = gateway.search(SearchQuery.parse("red fox"), 2)
    with pytest.raises(MuseProblem) as error:
        asyncio.run(search)
    assert error.value.problem.type.endswith("#protocol-changed")
    assert "chat search" in error.value.problem.detail


@pytest.mark.parametrize("status", [429, 503])
def test_a_refused_change_is_sent_once_and_makes_the_next_request_wait(
    fake_hatch, status
) -> None:
    from tests.pacing import FakeClock, clocked_pacer

    clock = FakeClock()
    sent = _replies(fake_hatch, _PAUSE, status)
    _replies(fake_hatch, _SESSIONS, 200)
    gateway = _counting_gateway(fake_hatch, clocked_pacer(clock))
    with pytest.raises(MuseProblem) as raised:
        _write(gateway)
    assert raised.value.problem.type.endswith("#write-unconfirmed")
    assert sent == [status]
    assert clock.slept == []
    assert asyncio.run(gateway.list_conversations(5)) == []
    assert clock.slept == [pytest.approx(2.0)]
