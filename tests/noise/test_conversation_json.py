"""Parsers for Muse's conversation JSON replies."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from musectl.adapters.noise.conversation_json import (
    HistoryPage,
    SessionRow,
    history_query,
    is_busy,
    parse_history,
    parse_sessions,
    primary_session,
)
from musectl.domain.conversation import (
    ConversationId,
    Cursor,
    Message,
    MessageRole,
    Transcript,
    transcript_cursor,
)
from musectl.domain.problem import MuseProblem

SID_A = "5b0e1c2e-7a41-4f55-9d0c-0d6f1d2a9a11"
SID_B = "c1f4a8d0-33b2-4e6e-8a57-6a1a3f0e2b22"
SID_C = "e7d2b9aa-90c1-4b1f-b3a4-2f7c5d8e1c33"


def _problem(call, *args) -> MuseProblem:
    with pytest.raises(MuseProblem) as info:
        call(*args)
    return info.value


def _session(sid: str = SID_A, **over: Any) -> dict[str, Any]:
    row = {
        "session_id": sid,
        "title": "Harbour sketch",
        "snippet": "ignored",
        "is_primary": False,
        "is_thread": False,
        "archived": False,
        "pinned": False,
        "status": "idle",
        "unread_count": 0,
        "created_at_ms": 1_700_000_000_000,
        "updated_at_ms": 1_700_000_100_000,
        "can_send_messages": True,
        "extra": "ignored",
    }
    row.update(over)
    return row


def _list(*rows: Any) -> dict[str, Any]:
    return {"ok": True, "result": {"sessions": list(rows)}}


def _event(mid: str, cseq: Any, **over: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "session_id": SID_A,
        "seq": 9,
        "content": "fallback text",
    }
    if cseq is not None:
        payload["chat_event_seq"] = cseq
    event = {
        "message_id": mid,
        "seq": 1,
        "role": "assistant",
        "display_text": f"text {mid}",
        "display_text_ready": True,
        "occurred_at_ms": 1_700_000_000_000,
        "resources": [],
        "payload": payload,
    }
    event.update(over)
    return event


def _history(*events: Any, **over: Any) -> dict[str, Any]:
    result = {
        "channel": "main",
        "has_more": False,
        "transcript_revision": 4,
        "chat_events": list(events),
    }
    result.update(over)
    return {"ok": True, "result": result}


SHAPE = "reply has an unexpected shape"


# --- sessions -------------------------------------------------------------


def test_parse_sessions_maps_row() -> None:
    (row,) = parse_sessions(
        _list(_session(is_thread=True, archived=True, pinned=True, unread_count=3))
    )
    assert isinstance(row, SessionRow)
    assert row.summary.id == ConversationId(SID_A)
    assert row.summary.title == "Harbour sketch"
    assert row.summary.updated_at == datetime.fromtimestamp(1_700_000_100, UTC)
    assert (
        row.is_primary,
        row.is_thread,
        row.archived,
        row.pinned,
        row.unread_count,
    ) == (
        False,
        True,
        True,
        True,
        3,
    )


@pytest.mark.parametrize("ms", [None, -5])
def test_parse_sessions_missing_or_negative_time(ms: int | None) -> None:
    (row,) = parse_sessions(_list(_session(updated_at_ms=ms)))
    assert row.summary.updated_at is None


@pytest.mark.parametrize("ms", [10**20, 10**15])
def test_parse_sessions_out_of_range_time_is_protocol_changed(ms: int) -> None:
    _list_arg = _list(_session(updated_at_ms=ms))
    with pytest.raises(MuseProblem) as exc:
        parse_sessions(_list_arg)
    assert exc.value.problem.type.endswith("#protocol-changed")


def test_parse_sessions_absent_time_and_empty_title() -> None:
    raw = _session(title="")
    del raw["updated_at_ms"]
    (row,) = parse_sessions(_list(raw))
    assert row.summary.updated_at is None
    assert row.summary.title is None


def test_parse_sessions_order_primary_pinned_recent() -> None:
    rows = parse_sessions(
        _list(
            _session("old", updated_at_ms=1000),
            _session("new", updated_at_ms=3000),
            _session("pin", pinned=True, updated_at_ms=500),
            _session("main", is_primary=True, updated_at_ms=1),
            _session("untimed", updated_at_ms=None),
        )
    )
    assert [r.summary.id.value for r in rows if r.summary.id] == [
        "main",
        "pin",
        "new",
        "old",
        "untimed",
    ]


def test_primary_session() -> None:
    rows = parse_sessions(_list(_session(SID_A), _session(SID_B, is_primary=True)))
    assert primary_session(rows) == ConversationId(SID_B)
    assert primary_session(parse_sessions(_list(_session(SID_A)))) is None
    assert primary_session(()) is None


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"result": {"sessions": []}},
        {"ok": "yes", "result": {"sessions": []}},
        {"ok": True},
        {"ok": True, "result": {}},
        {"ok": True, "result": {"sessions": {}}},
        _list("row"),
        _list(_session(session_id=7)),
        _list(_session(session_id="bad id!")),
        _list(_session(title=None)),
        _list(_session(is_primary="no")),
        _list(_session(unread_count=True)),
        _list(_session(unread_count="1")),
        _list(_session(updated_at_ms="soon")),
    ],
)
def test_parse_sessions_refuses_malformed(payload: Any) -> None:
    problem = _problem(parse_sessions, payload)
    assert problem.problem.type.endswith("#protocol-changed")
    assert SHAPE in str(problem)
    assert "session list" in str(problem)


def test_refusal_detail_hides_server_values() -> None:
    problem = _problem(parse_sessions, _list(_session(session_id="secret value!")))
    assert "secret" not in str(problem)


@pytest.mark.parametrize(
    "code", ["session_not_found", "NO_SUCH_SESSION", "Unknown_Session"]
)
def test_error_reply_maps_to_not_found(code: str) -> None:
    payload = {"ok": False, "error": {"code": code, "message": "hidden words"}}
    problem = _problem(parse_sessions, payload)
    assert problem.problem.type.endswith("#not-found")
    assert "hidden" not in str(problem)


@pytest.mark.parametrize(
    "error", [{"code": "boom", "message": "x"}, {"code": 5}, {}, "oops", None]
)
def test_error_reply_otherwise_protocol_changed(error: Any) -> None:
    problem = _problem(parse_history, {"ok": False, "error": error}, None)
    assert problem.problem.type.endswith("#protocol-changed")
    assert "chat history" in str(problem)


# --- history query --------------------------------------------------------


def test_history_query() -> None:
    assert history_query(50, None) == {
        "limit": "50",
        "max_bytes": "4000000",
        "transcript_mode": "messages",
    }
    q = history_query(5, ConversationId(SID_A), max_bytes=10)
    assert q["session_id"] == SID_A
    assert q["max_bytes"] == "10"


# --- history --------------------------------------------------------------


def test_parse_history_maps_message() -> None:
    page = parse_history(
        _history(
            _event("m1", 10, role="user"), has_more=True, transcript_revision="r7"
        ),
        None,
    )
    assert isinstance(page, HistoryPage)
    assert page.has_more is True
    assert page.revision == "r7"
    assert page.transcript.conversation is None
    (msg,) = page.transcript.messages
    assert msg == Message(
        id="m1",
        role=MessageRole.USER,
        text="text m1",
        media=(),
        created_at=datetime.fromtimestamp(1_700_000_000, UTC),
        complete=True,
        event_seq=10,
    )


def test_parse_history_revision_int_and_conversation() -> None:
    page = parse_history(_history(), ConversationId(SID_A))
    assert page.revision == "4"
    assert page.transcript == Transcript(ConversationId(SID_A), ())


def test_roles() -> None:
    page = parse_history(
        _history(
            _event("a", 1, role="assistant"),
            _event("b", 2, role="tool"),
            _event("c", 3, role="user"),
        ),
        None,
    )
    assert [m.role for m in page.transcript.messages] == [
        MessageRole.ASSISTANT,
        MessageRole.OTHER,
        MessageRole.USER,
    ]


@pytest.mark.parametrize("display", ["", None, "__missing__"])
def test_text_falls_back_to_payload_content(display: Any) -> None:
    ev = _event("a", 1, display_text=display)
    if display == "__missing__":
        del ev["display_text"]
    assert (
        parse_history(_history(ev), None).transcript.messages[0].text == "fallback text"
    )


def test_text_empty_when_both_missing() -> None:
    ev = _event("a", 1, display_text=None)
    del ev["payload"]["content"]
    assert parse_history(_history(ev), None).transcript.messages[0].text == ""


def test_missing_ready_flag_means_complete_and_false_is_incomplete() -> None:
    ev = _event("a", 1)
    del ev["display_text_ready"]
    msgs = parse_history(
        _history(ev, _event("b", 2, display_text_ready=False)), None
    ).transcript.messages
    assert [m.complete for m in msgs] == [True, False]


def test_missing_time_and_payload() -> None:
    ev = _event("a", 1)
    del ev["occurred_at_ms"]
    del ev["payload"]
    msg = parse_history(_history(ev), None).transcript.messages[0]
    assert msg.created_at is None
    assert msg.event_seq is None
    assert msg.text == "text a"


def test_ordering_by_chat_event_seq_none_last_and_dedupe_keeps_last() -> None:
    page = parse_history(
        _history(
            _event("late", 30, seq=1),
            _event("none", None, seq=2),
            _event("dup", 20, display_text="first"),
            _event("early", 10, seq=99),
            _event("dup", 25, display_text="second"),
        ),
        None,
    )
    assert [m.id for m in page.transcript.messages] == ["early", "dup", "late", "none"]
    assert page.transcript.messages[1].text == "second"


def test_duplicate_events_merge_and_dedupe_media_sources() -> None:
    first = _event("dup", 20, payload={"image_path": "workspace/a.png"})
    second = _event("dup", 25, display_text="final", payload={"content": "final"})
    (message,) = parse_history(_history(first, second), None).transcript.messages
    assert message.text == "final"
    assert [media.source for media in message.media] == ["workspace/a.png"]


def test_invalid_workspace_paths_become_unknown_media() -> None:
    (message,) = parse_history(
        _history(_event("a", 1, payload={"image_path": "workspace/../x.png"})), None
    ).transcript.messages
    assert message.media == ()
    assert message.unknown_media == 1


def test_recorded_missing_flag_is_preserved_on_media_link() -> None:
    (message,) = parse_history(
        _history(
            _event(
                "a",
                1,
                payload={
                    "data": {"images": [{"path": "workspace/a.png", "missing": True}]}
                },
            )
        ),
        None,
    ).transcript.messages
    assert len(message.media) == 1
    assert message.media[0].missing is True


def test_repeated_unknown_media_counts_only_once() -> None:
    event = _event(
        "a",
        1,
        resources=["unknown"],
        payload={"content": "fallback text", "chat_event_seq": 1},
    )
    (message,) = parse_history(_history(event, event), None).transcript.messages
    assert message.unknown_media == 1


def test_newer_media_copy_overrides_missing_flag() -> None:
    first = _event(
        "a",
        1,
        payload={"data": {"images": [{"path": "workspace/a.png", "missing": True}]}},
    )
    second = _event("a", 2, payload={"data": {"images": [{"path": "workspace/a.png"}]}})
    (message,) = parse_history(_history(first, second), None).transcript.messages
    assert message.media[0].missing is False


def test_sandbox_workspace_filename_keeps_hash_and_question_mark() -> None:
    (message,) = parse_history(
        _history(
            _event("a", 1, payload={"image_path": "sandbox:/workspace/Plan #2.md"})
        ),
        None,
    ).transcript.messages
    assert [media.source for media in message.media] == ["workspace/Plan #2.md"]


def test_media_extraction() -> None:
    resources = [
        {"kind": "image", "path": "https://cdn.example/a.png?sig=1#frag"},
        {"type": "video", "media_handle": "h-1"},
        {"mime_type": "audio/mpeg", "handle": "h-2", "path": ""},
        {"mime_type": "application/pdf", "path": "doc.pdf"},
        {"path": "plain"},
        {"kind": "image"},
        {"kind": "image", "path": "?only=query"},
        {"kind": 5, "path": "x"},
        "not a dict",
    ]
    (msg,) = parse_history(
        _history(_event("a", 1, resources=resources)), None
    ).transcript.messages
    assert msg.media == ()
    assert msg.unknown_media == len(resources)


@pytest.mark.parametrize(
    "payload",
    [
        {"ok": True, "result": []},
        {
            "ok": True,
            "result": {"has_more": "no", "transcript_revision": 1, "chat_events": []},
        },
        {
            "ok": True,
            "result": {
                "has_more": False,
                "transcript_revision": 1.5,
                "chat_events": [],
            },
        },
        {
            "ok": True,
            "result": {
                "has_more": False,
                "transcript_revision": True,
                "chat_events": [],
            },
        },
        {
            "ok": True,
            "result": {"has_more": False, "transcript_revision": 1, "chat_events": "x"},
        },
        _history("event"),
        _history(_event("a", 1, message_id=3)),
        _history(_event("a", 1, role=None)),
        _history(_event("a", 1, payload="x")),
        _history(_event("a", "1")),
        _history(_event("a", 1, display_text=4)),
        _history(_event("a", 1, display_text_ready="yes")),
        _history(_event("a", 1, resources="x")),
        _history(_event("a", 1, occurred_at_ms="now")),
    ],
)
def test_parse_history_refuses_malformed(payload: Any) -> None:
    problem = _problem(parse_history, payload, None)
    assert problem.problem.type.endswith("#protocol-changed")
    assert "chat history reply has an unexpected shape" in str(problem)


# --- cursor ---------------------------------------------------------------


def _msg(mid: str, seq: int | None, complete: bool = True) -> Message:
    return Message(mid, MessageRole.USER, "t", (), None, complete, seq)


def test_cursor_uses_last_of_complete_prefix() -> None:
    t = Transcript(
        None, (_msg("a", 3), _msg("b", 7), _msg("c", 9, False), _msg("d", 11))
    )
    assert transcript_cursor(t) == Cursor(7, "b")


def test_cursor_all_complete_and_empty() -> None:
    assert transcript_cursor(Transcript(None, (_msg("a", 3), _msg("b", 8)))) == Cursor(
        8, "b"
    )
    assert transcript_cursor(Transcript(None, ())) == Cursor()
    assert transcript_cursor(Transcript(None, (_msg("a", 3, False),))) == Cursor()


def test_cursor_without_sequence() -> None:
    assert transcript_cursor(Transcript(None, (_msg("a", None),))) == Cursor()


# --- busy -----------------------------------------------------------------


def _task(status: Any) -> dict[str, Any]:
    return {
        "type": "event",
        "event": "task.status",
        "seq": 1,
        "payload": {"status": status},
    }


@pytest.mark.parametrize("status", ["active", "running", "pending", "ACTIVE"])
def test_is_busy_true(status: str) -> None:
    assert is_busy([_task("completed"), _task(status)]) is True


def test_is_busy_false_cases() -> None:
    other = {"event": "agent.status", "payload": {"status": "active"}}
    assert is_busy([]) is False
    assert is_busy([other]) is False
    assert is_busy([_task("active"), _task("completed"), other]) is False


@pytest.mark.parametrize("bad", ["x", [_task(1)], None])
def test_is_busy_refuses_malformed(bad: Any) -> None:

    events = (
        [{"event": "task.status", "payload": {"status": 1}}]
        if isinstance(bad, list)
        else [bad]
    )
    problem = _problem(is_busy, events)
    assert problem.problem.type.endswith("#protocol-changed")
    assert "subscribe reply has an unexpected shape" in str(problem)


def test_is_busy_refuses_task_status_without_payload() -> None:
    assert _problem(is_busy, [{"event": "task.status"}]).problem.type.endswith(
        "#protocol-changed"
    )
