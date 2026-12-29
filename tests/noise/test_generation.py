"""Generating without a browser, against the fake service. No real wait."""

from __future__ import annotations

import asyncio
import json
import time
from itertools import count

import pytest

from musectl.adapters.noise.bootstrap import HatchBootstrap
from musectl.adapters.noise.connection import HatchConnection
from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.generation import NoiseGenerator
from musectl.adapters.noise.secret import Secret
from musectl.domain.conversation import ChatChoice, ConversationId
from musectl.domain.media import MediaKind, Turn
from musectl.domain.problem import MuseProblem, NotSent
from tests.noise.fake_hatch import ndjson
from tests.pacing import quiet_pacer

OLD_MS = 1_000_000_000_000  # long ago
MP3 = b"ID3" + b"\0" * 61


def event(mid, seq, role="assistant", text="", audio=None, at=OLD_MS):
    payload: dict[str, object] = {"chat_event_seq": seq}
    if audio:
        payload["data"] = {"audio": {"path": f"sandbox:/workspace/{audio}"}}
    return {
        "message_id": mid,
        "role": role,
        "display_text": text,
        "occurred_at_ms": at,
        "payload": payload,
    }


OLD = [event("u0", 1, "user", "old"), event("a0", 2, audio="old.mp3")]
ASKED = [*OLD, event("u1", 3, "user", "new")]


class Chat:
    """The service: a history that moves on one step per read, and the sends it got."""

    def __init__(self, fake, *steps, ack=({"message_id": "u1"},)):
        fake.reset()
        self.fake, self.steps = fake, list(steps)
        fake.routes[("POST", "/chat/stream")] = lambda _: ndjson(list(ack))
        for query in ("", "&session_id=side-1"):
            path = f"/chat/history?limit=20&max_bytes=4000000&transcript_mode=messages{query}"
            fake.routes[("GET", path)] = self._history
        fake.routes[("GET", "/api/fs/raw/workspace/new.mp3")] = lambda _: (200, MP3)
        self.stat = lambda _: (
            200,
            json.dumps(
                {"ok": True, "result": {"path": "workspace/new.mp3", "name": "new.mp3",
                 "type": "file", "size": len(MP3)}}
            ).encode(),
        )  # fmt: skip

    def _history(self, _):
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, int):
            return step, b"{}"
        result = {"has_more": False, "transcript_revision": 1, "chat_events": step}
        return 200, json.dumps({"ok": True, "result": result}).encode()

    @property
    def sent(self):
        return [
            json.loads(r.body) for r in self.fake.received if r.path == "/chat/stream"
        ]


def run(fake, turn=None, **stat):
    async def boot(_):
        return HatchBootstrap(
            Secret("vm"), Secret(fake.url), Secret("a"), None, "en-US", "acct"
        )

    async def connect(params, *, flow, locale, endpoint):
        return await HatchConnection.open(
            params, flow=flow, locale=locale, endpoint=fake.endpoint
        )

    async def no_wait(_):
        return None

    ticks = count(step=5)
    gateway = NoiseGateway("cookies", boot, connect, pacer=quiet_pacer())
    generator = NoiseGenerator(gateway, sleep=no_wait, clock=lambda: next(ticks))
    return asyncio.run(
        generator.generate(turn or Turn("say hi", MediaKind.AUDIO, 300.0))
    )


def slug(error):
    return error.value.problem.type.rsplit("#", 1)[-1]


@pytest.fixture
def read_file(monkeypatch):
    """The file read has its own tests; here it only names the path it was asked for."""

    async def read_bytes(_self, ref, _max):
        return ref.path.text.encode()

    monkeypatch.setattr(NoiseGateway, "read_bytes", read_bytes)


def test_the_file_after_the_accepted_prompt_is_returned(fake_hatch, read_file) -> None:
    done = [*ASKED, event("t1", 4, text="here"), event("a1", 5, audio="new.mp3")]
    chat = Chat(fake_hatch, OLD, ASKED, done)
    assert run(fake_hatch).data == b"workspace/new.mp3"
    (body,) = chat.sent
    assert body["items"] == [{"type": "text", "text": "say hi"}]
    assert "session_id" not in body


def test_a_side_chat_is_named_in_the_send_and_the_result(fake_hatch, read_file) -> None:
    chat = Chat(fake_hatch, OLD, [*ASKED, event("a1", 4, audio="new.mp3")])
    side = ConversationId("side-1")
    made = run(fake_hatch, Turn("say hi", MediaKind.AUDIO, 300.0, chat=side))
    assert made.chat == side
    assert chat.sent[0]["session_id"] == "side-1"


def test_a_file_after_a_later_prompt_is_not_ours(fake_hatch, read_file) -> None:
    later = [
        *ASKED,
        event("u2", 4, "user", "other"),
        event("a2", 5, audio="other.mp3"),
    ]
    Chat(fake_hatch, OLD, later)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == "generation-timeout"


def test_two_files_are_ambiguous(fake_hatch, read_file) -> None:
    two = [*ASKED, event("a1", 4, audio="new.mp3"), event("a2", 5, audio="b.mp3")]
    Chat(fake_hatch, OLD, two)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == "ambiguous-result"


@pytest.mark.parametrize(
    ("newest", "refused"),
    [
        ([event("u9", 3, "user", "draw", at=int(time.time() * 1000))], True),
        ([event("u9", 3, "user", "draw")], False),
    ],
)
def test_a_prompt_still_running_refuses_before_the_send(
    fake_hatch, read_file, newest, refused
) -> None:
    done = [*ASKED, event("a1", 5, audio="new.mp3")]
    chat = Chat(fake_hatch, [*OLD, *newest], done)
    if not refused:
        assert run(fake_hatch).data
        return
    with pytest.raises(NotSent) as error:
        run(fake_hatch)
    assert slug(error) == "busy"
    assert chat.sent == []


def test_a_text_only_answer_is_reported_without_its_link(fake_hatch) -> None:
    text = "I cannot do that, see https://muse.ai/session/abc"
    Chat(fake_hatch, OLD, [*ASKED, event("t1", 4, text=text)])
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == "no-media"
    assert "I cannot do that" in error.value.problem.detail
    assert "muse.ai/session" not in error.value.problem.detail


@pytest.mark.parametrize(
    ("ack", "steps", "expected"),
    [
        (({"other": 1},), [OLD, ASKED], "submit-unconfirmed"),
        (({"message_id": "u1"},), [OLD, 500], "generation-timeout"),
        (({"message_id": "u1"},), [OLD, ASKED], "generation-timeout"),
    ],
)
def test_no_failure_after_the_send_repeats_it(
    fake_hatch, read_file, ack, steps, expected
) -> None:
    chat = Chat(fake_hatch, *steps, ack=ack)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == expected
    assert not isinstance(error.value, NotSent)
    assert len(chat.sent) == 1


@pytest.mark.parametrize("fault", ["reset_on", "close_after_request"])
def test_a_connection_lost_at_the_send_is_unconfirmed(fake_hatch, fault) -> None:
    chat = Chat(fake_hatch, OLD, ASKED)
    setattr(fake_hatch, fault, "/chat/stream")
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == "submit-unconfirmed"
    assert not isinstance(error.value, NotSent)
    assert len(chat.sent) == 1


@pytest.mark.parametrize(
    "turn",
    [
        Turn("x", MediaKind.VIDEO, 300.0),
        Turn("x", MediaKind.IMAGE, 300.0, chat=ChatChoice.NEW),
    ],
)
def test_what_needs_the_browser_is_refused_unsent(fake_hatch, turn) -> None:
    chat = Chat(fake_hatch, OLD)
    with pytest.raises(NotSent) as error:
        run(fake_hatch, turn)
    assert slug(error) == "invalid-input"
    assert fake_hatch.received == chat.sent == []
