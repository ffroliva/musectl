"""The complete chat list and the one request that deletes a chat, against the fake Hatch."""

from __future__ import annotations

import asyncio
import json

import pytest

from musectl.domain.conversation import ConversationId, DeleteReply
from musectl.domain.problem import MuseProblem, NotSent
from tests.noise.test_gateway import _counting_gateway
from tests.pacing import FakeClock, clocked_pacer, quiet_pacer

LIST = ("GET", "/api/session/list")
DELETE = ("POST", "/session/delete")
SIDE = ConversationId.parse("s-side")


@pytest.fixture(autouse=True)
def _clean(fake_hatch):
    fake_hatch.reset()


def _row(name: str, *, primary: bool = False) -> dict[str, object]:
    return {
        "session_id": name,
        "title": name,
        "updated_at_ms": 1_767_225_600_000,
        "is_primary": primary,
        "is_thread": not primary,
        "archived": False,
        "pinned": False,
        "unread_count": 0,
    }


def _lists(fake_hatch, *rows) -> None:
    body = json.dumps({"ok": True, "result": {"sessions": rows}}).encode()
    fake_hatch.routes[LIST] = lambda _: (200, body)


def _delete(fake_hatch, pacer=None) -> DeleteReply:
    gateway = _counting_gateway(fake_hatch, pacer or quiet_pacer())
    return asyncio.run(gateway.delete_conversation(SIDE))


def _slug(raised) -> str:
    return raised.value.problem.type.rsplit("#", 1)[-1]


def test_the_complete_list_goes_beyond_the_highest_limit(fake_hatch):
    _lists(fake_hatch, *(_row(f"s-{i}") for i in range(250)), _row("m", primary=True))
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    rows = asyncio.run(gateway.all_conversations())
    assert len(rows) == 251
    assert [row.summary.id for row in rows if row.primary] == [
        ConversationId.parse("m")
    ]


@pytest.mark.parametrize("primaries", [0, 2])
def test_the_complete_list_needs_exactly_one_main_chat(fake_hatch, primaries):
    mains = [_row(f"m-{i}", primary=True) for i in range(primaries)]
    _lists(fake_hatch, _row("s-side"), *mains)
    gateway = _counting_gateway(fake_hatch, quiet_pacer())
    request = gateway.all_conversations()
    with pytest.raises(MuseProblem) as raised:
        asyncio.run(request)
    assert _slug(raised) == "protocol-changed"


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (200, {"ok": True}, DeleteReply.ACCEPTED),
        (200, {"ok": True, "result": {}}, DeleteReply.ACCEPTED),
        (200, {"ok": False, "error": {"code": "conflict"}}, DeleteReply.CONFLICT),
        (409, {"ok": False, "error": {"code": "conflict"}}, DeleteReply.CONFLICT),
        (200, {"ok": False, "error": {"code": "conflicting"}}, DeleteReply.REFUSED),
        (200, {"ok": False}, DeleteReply.REFUSED),
        (200, {"ok": False, "error": "conflict"}, DeleteReply.REFUSED),
        (404, {}, DeleteReply.REFUSED),
        (500, {"ok": True}, DeleteReply.REFUSED),
        (429, {}, DeleteReply.REFUSED),
        (503, {}, DeleteReply.REFUSED),
    ],
)
def test_a_delete_is_one_request_and_reports_the_answer(
    fake_hatch, status, body, expected
):
    fake_hatch.routes[DELETE] = lambda _: (status, json.dumps(body).encode())
    assert _delete(fake_hatch) is expected
    (sent,) = fake_hatch.received
    actual = (sent.verb, sent.path)
    assert actual == DELETE
    assert json.loads(sent.body) == {
        "method": "/api/session/delete",
        "session_id": "s-side",
    }


@pytest.mark.parametrize("body", [b"", b"not json", b"\xff", b"[]", b"{}"])
def test_an_unreadable_answer_is_neither_accepted_nor_not_sent(fake_hatch, body):
    fake_hatch.routes[DELETE] = lambda _: (200, body)
    with pytest.raises(MuseProblem) as raised:
        _delete(fake_hatch)
    assert _slug(raised) == "protocol-changed"
    assert not isinstance(raised.value, NotSent)
    assert len(fake_hatch.received) == 1


def test_an_unreadable_refusal_is_still_a_refusal(fake_hatch):
    fake_hatch.routes[DELETE] = lambda _: (502, b"<html>")
    assert _delete(fake_hatch) is DeleteReply.REFUSED


def test_a_connection_lost_after_the_send_is_not_called_unsent(fake_hatch):
    fake_hatch.close_after_request = DELETE[1]
    with pytest.raises(MuseProblem) as raised:
        _delete(fake_hatch)
    assert not isinstance(raised.value, NotSent)
    assert len(fake_hatch.received) == 1


def test_a_connection_that_never_opened_sent_nothing(fake_hatch):
    fake_hatch.upgrade_status = 500
    with pytest.raises(NotSent):
        _delete(fake_hatch)
    assert fake_hatch.received == []


def test_the_read_back_waits_after_a_limit(fake_hatch):
    clock = FakeClock()
    fake_hatch.routes[DELETE] = lambda _: (429, b"{}")
    _lists(fake_hatch, _row("m", primary=True))
    pacer = clocked_pacer(clock)
    gateway = _counting_gateway(fake_hatch, pacer)

    async def delete_then_list():
        await gateway.delete_conversation(SIDE)
        before = clock.now
        await gateway.all_conversations()
        return clock.now - before

    assert asyncio.run(delete_then_list()) >= pacer.backoff_s[0]


def test_a_read_only_session_refuses_a_delete(fake_hatch):
    gateway = _counting_gateway(fake_hatch, quiet_pacer())

    async def inside():
        async with gateway.session():
            await gateway.delete_conversation(SIDE)

    request = inside()
    with pytest.raises(NotSent):
        asyncio.run(request)
    assert fake_hatch.received == []
