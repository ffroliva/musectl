"""``musectl approvals list``: one safe line per request, and nothing hidden in silence."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from musectl.account import Approval, Approvals
from musectl.cli import run

SOON = datetime(2027, 1, 2, tzinfo=UTC)
HOSTILE = "Pay\nNothing is waiting for your approval.\x1b[2K\u202e"


class Muse:
    def __init__(self, found: Approvals) -> None:
        self.found = found

    async def approvals(self, now: datetime) -> Approvals:
        assert now.tzinfo is UTC
        return self.found


def _run(deps, found: Approvals, *extra: str) -> int:
    muse = Muse(found)
    return run(["approvals", "list", *extra], replace(deps, account=muse))


def test_nothing_waiting_is_said_in_words(deps, capsys) -> None:
    assert _run(deps, Approvals((), 0, ())) == 0
    assert capsys.readouterr().out == "Nothing is waiting for your approval.\n"


@pytest.mark.parametrize("field", ["id", "title", "question"])
def test_text_from_muse_cannot_start_a_line_or_move_the_cursor(
    deps, capsys, field
) -> None:
    item = replace(
        Approval("a1", "Send", "Allow?", None, None, SOON), **{field: HOSTILE}
    )
    assert _run(deps, Approvals((item,), 0, ())) == 0
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1
    assert "\x1b" not in out
    assert "\u202e" not in out


def test_expired_requests_are_told_and_nothing_waits(deps, capsys) -> None:
    assert _run(deps, Approvals((), 2, ())) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Nothing is waiting for your approval.",
        "Left out, expired: 2",
    ]


def test_an_unknown_status_may_wait_so_nothing_waiting_is_not_said(
    deps, capsys
) -> None:
    found = Approvals((), 2, ("held", "a\nb", "held"))
    assert _run(deps, found) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Left out, expired: 2",
        "Left out, unknown status: 3 a b, held",
    ]


def test_json_has_every_field_and_the_count(deps, capsys) -> None:
    item = Approval("a1", "Send", "Allow?", "A reply", None, SOON)
    assert _run(deps, Approvals((item,), 1, ("held",)), "--json") == 0
    body = json.loads(capsys.readouterr().out)
    assert body["left_out"] == 2
    assert body["approvals"] == [
        {
            "id": "a1",
            "title": "Send",
            "question": "Allow?",
            "why": "A reply",
            "requested_at": None,
            "expires_at": "2027-01-02T00:00:00+00:00",
        }
    ]
