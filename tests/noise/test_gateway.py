from __future__ import annotations

import asyncio
import json

import pytest

from musectl.adapters.noise.bootstrap import HatchBootstrap
from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.secret import Secret
from musectl.adapters.noise.wire import Header
from musectl.domain.conversation import ConversationId
from musectl.domain.problem import MuseProblem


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

    gateway = NoiseGateway("cookies", bootstrap_factory, open_connection)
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

    gateway = NoiseGateway("cookies", boot, open_connection)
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

    gateway = NoiseGateway("cookies", boot, open_connection)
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
        gateway = NoiseGateway("cookies", bootstrap_factory, open_connection)
        await gateway.list_conversations(5)
        return await gateway.account_key()

    assert asyncio.run(read_then_key()) == "account-1"
    assert boots == [1]
