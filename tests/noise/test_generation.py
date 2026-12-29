"""Generating without a browser, against the fake service. No real wait."""

from __future__ import annotations

import asyncio
import json
import time
from itertools import count
from pathlib import Path

import pytest

from musectl.adapters.noise.bootstrap import HatchBootstrap
from musectl.adapters.noise.connection import HatchConnection
from musectl.adapters.noise.gateway import NoiseGateway
from musectl.adapters.noise.generation import NoiseGenerator
from musectl.adapters.noise.secret import Secret
from musectl.domain.conversation import ChatChoice, ConversationId
from musectl.domain.history import NOTHING_SENT
from musectl.domain.media import MediaKind, Turn
from musectl.domain.problem import (
    MuseProblem,
    NotSent,
    invalid_input,
    network,
    not_logged_in,
    protocol_changed,
    quota_exhausted,
)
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
            path = f"/chat/history?limit=100&max_bytes=4000000&transcript_mode=messages{query}"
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


def run(fake, turn=None, boots=None, lost=None):
    boots = [] if boots is None else boots

    async def boot(_):
        boots.append(1)
        if lost is not None and len(boots) > 2:  # everything after the send
            raise lost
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


VIDEO = Turn("private clip", MediaKind.VIDEO, 300.0)
CLIP = {"path": "sandbox:/workspace/new.mp4"}


def videos(seq, *rows):
    reply = event(f"v{seq}", seq)
    reply["payload"]["data"] = {"videos": list(rows)}
    return reply


def images(seq, *rows):
    reply = event(f"i{seq}", seq)
    reply["payload"]["data"] = {"images": list(rows)}
    return reply


FRAME = {"path": "workspace/frame.png"}
ATTACHMENT = event("v4", 4) | {"resources": [{"kind": "video", **CLIP}]}
MISSING = videos(4, CLIP | {"missing": True})


def test_a_generated_update_confirms_a_previously_missing_clip(fake_hatch, read_file):
    old = [
        event("u0", 1, "user", "draw", at=_now_ms()),
        videos(2, {"path": "workspace/old.mp4"}),
    ]
    chat = Chat(fake_hatch, old, [*ASKED, MISSING, videos(4, CLIP)])
    assert run(fake_hatch, VIDEO).data == b"workspace/new.mp4"
    assert len(chat.sent) == 1


def test_only_the_new_clip_after_a_long_preview_is_saved(fake_hatch, read_file):
    old = [OLD[0], videos(2, {"path": "workspace/old.mp4"})]
    old[1]["display_text"] = "You've reached your weekly video limit"
    preview = event("a1", 4, text="preparing")
    preview["payload"]["data"] = {
        "images": [{"path": "workspace/preview.png"}],
        "videos": [],
    }
    waiting = [*old, ASKED[-1], preview]
    done = [*waiting, videos(5, CLIP)]
    chat = Chat(fake_hatch, old, *[waiting] * 40, done)  # 200 s on the fake clock
    assert run(fake_hatch, VIDEO).data == b"workspace/new.mp4"
    assert len(chat.sent) == 1


@pytest.mark.parametrize(
    "answers",
    [
        [videos(4, CLIP, CLIP)],
        [videos(4, CLIP, None)],
        [videos(4, CLIP, {"path": "workspace/lost.mp4", "missing": True})],
        [videos(4, CLIP), videos(5, {"path": "workspace/other.mp4"})],
        [event("a1", 4) | {"resources": [{"kind": "video", **CLIP}]}],
        [videos(4, CLIP) | {"role": "tool"}],
        [MISSING, ATTACHMENT],
        [ATTACHMENT, MISSING],
        [videos(4, CLIP) | {"role": "tool"}, ATTACHMENT],
        [videos(4, CLIP, CLIP | {"missing": True}), ATTACHMENT],
    ],
)
def test_video_ambiguous_or_unattributed_media_is_refused(
    fake_hatch, read_file, answers
):
    chat = Chat(fake_hatch, OLD, [*ASKED, *answers])
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, VIDEO)
    assert slug(error) == "ambiguous-result"
    assert not isinstance(error.value, NotSent)
    assert len(chat.sent) == 1


@pytest.mark.parametrize(
    "answers",
    [
        [
            event(
                "a1",
                4,
                text="You've reached your weekly video limit https://muse.ai/private",
            )
        ],
        [event("u2", 4, "user", "other"), videos(5, CLIP)],
        [
            event("a1", 4)
            | {"payload": {"chat_event_seq": 4, "image_path": "workspace/frame.png"}}
        ],
    ],
)
def test_video_without_its_own_clip_times_out(fake_hatch, read_file, answers):
    chat = Chat(fake_hatch, OLD, [*ASKED, *answers])
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, VIDEO)
    assert slug(error) == "generation-timeout"
    detail = error.value.problem.detail
    assert "was sent" in detail
    assert "check the chat" in detail
    assert "private" not in detail
    assert len(chat.sent) == 1


def test_video_quota_failure_after_acceptance_is_final(fake_hatch):
    chat = Chat(fake_hatch, OLD, ASKED)
    failure = quota_exhausted.not_sent("limit")
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, VIDEO, lost=failure)
    assert slug(error) == "quota-exhausted"
    assert not isinstance(error.value, NotSent)
    assert len(chat.sent) == 1


@pytest.mark.parametrize("history", [OLD, [*OLD, event("u1", 3)]])
def test_video_requires_the_accepted_user_message(fake_hatch, read_file, history):
    chat = Chat(fake_hatch, OLD, [*history, videos(4, CLIP)])
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, VIDEO)
    assert slug(error) == "generation-timeout"
    assert len(chat.sent) == 1


def test_video_rejects_an_acceptance_id_from_before_the_send(fake_hatch, read_file):
    old = [OLD[0], videos(2, CLIP)]
    chat = Chat(fake_hatch, old, ack=({"message_id": "u0"},))
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, VIDEO)
    assert slug(error) == "ambiguous-result"
    assert not isinstance(error.value, NotSent)
    assert len(chat.sent) == 1


@pytest.mark.parametrize(
    "replies",
    [
        [images(2, FRAME | {"missing": True})],
        [images(2, FRAME) | {"role": "tool"}],
        [images(2, FRAME), videos(3, CLIP | {"missing": True})],
        [images(2, FRAME), ATTACHMENT],
        [videos(2, CLIP | {"missing": True})],
        [videos(2, CLIP) | {"role": "tool"}],
        [ATTACHMENT],
        [videos(2, CLIP, None)],
        [videos(2, CLIP, CLIP | {"missing": True})],
        [event("a0", 2, audio="preview.mp3")],
        [videos(2, CLIP), videos(3, {"path": "workspace/second.mp4"})],
    ],
)
def test_recent_unconfirmed_media_blocks_direct_video(fake_hatch, read_file, replies):
    recent = event("u0", 1, "user", "draw", at=int(time.time() * 1000))
    chat = Chat(fake_hatch, [recent, *replies], [*ASKED, videos(4, CLIP)])
    with pytest.raises(NotSent) as error:
        run(fake_hatch, VIDEO)
    assert slug(error) == "busy"
    assert chat.sent == []


def test_a_finished_image_does_not_block_direct_video(fake_hatch, read_file):
    old = [event("u0", 1, "user", "draw", at=_now_ms()), images(2, FRAME)]
    chat = Chat(fake_hatch, old, [*old, ASKED[-1], videos(4, CLIP)])
    assert run(fake_hatch, VIDEO).data == b"workspace/new.mp4"
    assert len(chat.sent) == 1


def test_oversized_clip_can_be_recovered_without_resubmission(fake_hatch, monkeypatch):
    chat = Chat(fake_hatch, OLD, [*ASKED, videos(4, CLIP)])

    async def too_large(_self, _ref, limit):
        assert limit == 64 * 1024 * 1024
        raise invalid_input("too large")

    monkeypatch.setattr(NoiseGateway, "read_bytes", too_large)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, VIDEO)
    assert slug(error) == "capture-failed"
    assert "files get workspace/new.mp4" in error.value.problem.detail
    assert not isinstance(error.value, NotSent)
    assert len(chat.sent) == 1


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
        (
            [
                event("u9", 3, "user", "say", at=int(time.time() * 1000)),
                event("a9", 4, audio="prior.mp3"),
            ],
            False,
        ),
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


def test_a_stop_while_reconnecting_after_the_send_is_never_unsent(
    fake_hatch, monkeypatch
) -> None:
    from musectl.domain.problem import interrupted

    chat = Chat(fake_hatch, OLD, ASKED)
    open_connection = NoiseGateway._open

    async def stopped(self):
        if chat.sent:
            raise interrupted.not_sent("stopped")
        return await open_connection(self)

    monkeypatch.setattr(NoiseGateway, "_open", stopped)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert len(chat.sent) == 1
    assert slug(error) == "interrupted"
    assert not isinstance(error.value, NotSent)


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
        Turn("x", MediaKind.VIDEO, 300.0, files=(Path("frame.png"),)),
        Turn("x", MediaKind.IMAGE, 300.0, chat=ChatChoice.NEW),
    ],
)
def test_what_needs_the_browser_is_refused_unsent(fake_hatch, turn) -> None:
    chat = Chat(fake_hatch, OLD)
    with pytest.raises(NotSent) as error:
        run(fake_hatch, turn)
    assert slug(error) == "invalid-input"
    assert fake_hatch.received == chat.sent == []


def _now_ms(minutes_ago: float = 0.0) -> int:
    return int((time.time() - minutes_ago * 60) * 1000)


def test_an_older_prompt_still_running_refuses_before_the_send(fake_hatch) -> None:
    busy = [
        *OLD,
        event("ua", 3, "user", "first", at=_now_ms(10)),
        event("ub", 4, "user", "second", at=_now_ms(5)),
        event("b1", 5, audio="b.mp3", at=_now_ms(4)),
    ]
    chat = Chat(fake_hatch, busy)
    with pytest.raises(NotSent) as error:
        run(fake_hatch)
    assert slug(error) == "busy"
    assert chat.sent == []


def test_a_prompt_from_another_window_in_between_is_ambiguous(
    fake_hatch, read_file
) -> None:
    raced = [
        *OLD,
        event("other", 3, "user", "theirs", at=_now_ms()),
        event("u1", 4, "user", "new", at=_now_ms()),
        event("a1", 5, audio="theirs.mp3", at=_now_ms()),
    ]
    Chat(fake_hatch, OLD, raced)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == "ambiguous-result"


def test_a_message_without_a_sequence_number_is_not_an_answer(
    fake_hatch, read_file
) -> None:
    stray = event("s1", 0, audio="stray.mp3")
    del stray["payload"]["chat_event_seq"]
    Chat(fake_hatch, OLD, [*ASKED, stray])
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == "generation-timeout"


def test_an_empty_answer_does_not_end_the_wait(fake_hatch, read_file) -> None:
    waiting = [*ASKED, event("t1", 4)]
    done = [*waiting, event("a1", 5, audio="new.mp3")]
    Chat(fake_hatch, OLD, *[waiting] * 12, done)
    assert run(fake_hatch, Turn("x", MediaKind.AUDIO, 900.0)).data


@pytest.mark.parametrize("status", [429, 401])
def test_a_limit_or_a_lost_session_stops_the_reads(fake_hatch, status) -> None:
    chat = Chat(fake_hatch, OLD, status)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    reads = [r for r in fake_hatch.received if r.path.startswith("/chat/history")]
    assert len(reads) == 2
    assert slug(error) not in NOTHING_SENT
    assert "was sent" in error.value.problem.detail
    assert len(chat.sent) == 1


def test_the_reads_while_waiting_share_one_connection(fake_hatch, read_file) -> None:
    Chat(fake_hatch, OLD, *[ASKED] * 8, [*ASKED, event("a1", 4, audio="new.mp3")])
    boots: list[int] = []
    run(fake_hatch, boots=boots)
    assert len(boots) <= 4  # the first read, the account key, the send, the wait


def test_a_download_that_fails_once_is_read_again(fake_hatch, monkeypatch) -> None:
    Chat(fake_hatch, OLD, [*ASKED, event("a1", 4, audio="new.mp3")])
    tries: list[str] = []

    async def read_bytes(_self, ref, _max):
        tries.append(ref.path.text)
        if len(tries) == 1:
            raise network("cut")
        return MP3

    monkeypatch.setattr(NoiseGateway, "read_bytes", read_bytes)
    assert run(fake_hatch).data == MP3
    assert len(tries) == 2


def test_a_file_that_cannot_be_read_is_named(fake_hatch, monkeypatch) -> None:
    Chat(fake_hatch, OLD, [*ASKED, event("a1", 4, audio="new.mp3")])

    async def read_bytes(_self, _ref, _max):
        raise invalid_input("too large")

    monkeypatch.setattr(NoiseGateway, "read_bytes", read_bytes)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == "capture-failed"
    assert "workspace/new.mp3" in error.value.problem.detail


@pytest.mark.parametrize("ack", [{"message_id": "u1"}, {"other": 1}])
def test_a_failure_in_a_side_chat_names_it(fake_hatch, ack) -> None:
    Chat(fake_hatch, OLD, ASKED, ack=(ack,))
    side = ConversationId("side-1")
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, Turn("x", MediaKind.AUDIO, 60.0, chat=side))
    assert "side-1" in json.dumps(error.value.problem.to_dict())


def test_a_read_that_works_again_clears_the_reason(fake_hatch) -> None:
    Chat(fake_hatch, OLD, 500, ASKED)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert slug(error) == "generation-timeout"
    assert "last read failed" not in error.value.problem.detail


def test_the_suggested_download_command_is_quoted(fake_hatch, monkeypatch) -> None:
    name = "my clip; echo hi.mp3"
    Chat(fake_hatch, OLD, [*ASKED, event("a1", 4, audio=name)])

    async def read_bytes(_self, _ref, _max):
        raise invalid_input("too large")

    monkeypatch.setattr(NoiseGateway, "read_bytes", read_bytes)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert f"files get 'workspace/{name}'" in error.value.problem.detail


def test_an_unreadable_reply_before_the_send_counts_as_nothing_sent(fake_hatch) -> None:
    chat = Chat(fake_hatch, 500)
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch)
    assert chat.sent == []
    assert slug(error) in NOTHING_SENT


def test_an_upgrade_refused_after_the_send_is_not_unsent(fake_hatch) -> None:
    chat = Chat(fake_hatch, OLD, ASKED)

    def answer_then_refuse(_):
        fake_hatch.upgrade_status = 502
        return ndjson([{"message_id": "u1"}])

    fake_hatch.routes[("POST", "/chat/stream")] = answer_then_refuse
    boots: list[int] = []
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, boots=boots)
    assert len(boots) > 3  # it was refused, and tried again
    assert slug(error) not in NOTHING_SENT
    assert not isinstance(error.value, NotSent)
    assert len(chat.sent) == 1


@pytest.mark.parametrize(
    "lost",
    [
        protocol_changed.not_sent("changed page"),
        network.not_sent("unreachable"),
        not_logged_in.not_sent("signed out"),
    ],
)
def test_a_connection_that_cannot_open_after_the_send_is_not_unsent(
    fake_hatch, lost
) -> None:
    chat = Chat(fake_hatch, OLD, ASKED)
    boots: list[int] = []
    with pytest.raises(MuseProblem) as error:
        run(fake_hatch, boots=boots, lost=lost)
    assert len(boots) > 2
    assert slug(error) not in NOTHING_SENT
    assert not isinstance(error.value, NotSent)
    assert len(chat.sent) == 1
