"""What waits for the user's approval: the pending list alone, and nothing of the payload."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from musectl.account import AccountReader, Approval, Approvals
from musectl.domain.problem import MuseProblem, network
from tests.account.test_account import Source

NOW = datetime(2026, 12, 30, tzinfo=UTC)
SOON = NOW + timedelta(hours=1)


def _ms(when: datetime) -> int:
    return int(when.timestamp() * 1000)


def _item(id: str = "a1", **over: Any) -> dict[str, Any]:
    return {
        "approval_id": id,
        "status": "pending",
        "requested_at_ms": _ms(NOW),
        "request_expires_at_ms": _ms(SOON),
        "display": {
            "display_name": "Mail",
            "summary_title": "Send a mail",
            "permission_question": {"text": "Allow {assistant} to send it?"},
            "short_explanation": "{assistant} wrote a reply",
        },
        "payload": {"private_key_name": "private value"},
    } | over


def _read(*items: Any, **reply: Any) -> Approvals:
    body = {"pending_approvals": list(items), "recent_approvals": [], **reply}
    return _of(body)


def _of(body: object) -> Approvals:
    reader = AccountReader(Source({("approvals", ""): body}))
    return asyncio.run(reader.approvals(NOW))


def _slug(call: Any) -> str:
    with pytest.raises(MuseProblem) as raised:
        call()
    return raised.value.problem.type.rsplit("#", 1)[-1]


def test_a_waiting_request_is_read_in_milliseconds_and_names_muse() -> None:
    assert _read(_item()) == Approvals(
        (
            Approval(
                "a1",
                "Send a mail",
                "Allow Muse to send it?",
                "Muse wrote a reply",
                NOW,
                SOON,
            ),
        ),
        0,
        (),
    )


def test_the_payload_reaches_no_field() -> None:
    assert "private" not in repr(_read(_item()))


def test_the_display_name_stands_in_for_a_missing_title() -> None:
    (item,) = _read(_item(display={"display_name": "Mail"})).items
    assert (item.title, item.question, item.why) == ("Mail", None, None)


@pytest.mark.parametrize("display", [None, "text", [], {"permission_question": "x"}])
def test_a_request_without_readable_text_is_still_listed(display: object) -> None:
    (item,) = _read(_item(display=display)).items
    assert (item.id, item.title, item.question) == ("a1", None, None)


def test_the_soonest_expiry_comes_first_and_none_last() -> None:
    late = _item("late", request_expires_at_ms=_ms(NOW + timedelta(days=1)))
    never = _item("never", request_expires_at_ms=None)
    found = _read(never, late, _item("soon"))
    assert [item.id for item in found.items] == ["soon", "late", "never"]


@pytest.mark.parametrize("value", [None, "soon", 0, -5, 10**20, True])
def test_an_unreadable_expiry_keeps_the_request(value: object) -> None:
    (item,) = _read(_item(request_expires_at_ms=value)).items
    assert item.expires_at is None


def test_an_expired_request_is_counted_and_never_an_error() -> None:
    assert _read(_item(request_expires_at_ms=_ms(NOW))) == Approvals((), 1, ())


def test_an_approved_request_is_neither_listed_nor_counted() -> None:
    assert _read(_item(status="approved")) == Approvals((), 0, ())


def test_an_unknown_status_is_told_even_when_it_is_the_only_request() -> None:
    assert _read(_item(status="held")) == Approvals((), 0, ("held",))


def test_a_status_named_none_is_unknown_and_not_missing() -> None:
    assert _read(_item(status="none")) == Approvals((), 0, ("none",))


def test_an_empty_status_is_unknown_and_not_missing() -> None:
    assert _read(_item(status="")) == Approvals((), 0, ("empty",))


def test_a_missing_status_beside_a_readable_one_is_told() -> None:
    assert _read(_item(), _item("a2", status=None)).unknown == ("missing",)


def test_no_status_at_all_is_a_changed_protocol() -> None:
    assert _slug(lambda: _read(_item(status=None))) == "protocol-changed"


def test_the_recent_list_is_ignored() -> None:
    assert _read(recent_approvals=[_item()]) == Approvals((), 0, ())


@pytest.mark.parametrize(
    "body",
    [
        {"recent_approvals": []},
        {"pending_approvals": None, "recent_approvals": []},
        {"pending_approvals": ["text"]},
        {"pending_approvals": [_item(approval_id=None)]},
    ],
)
def test_a_reply_without_the_list_or_an_id_is_a_changed_protocol(body: object) -> None:
    assert _slug(lambda: _of(body)) == "protocol-changed"


def test_an_account_without_the_feature_is_not_found() -> None:
    refused = network("HTTP status 501")
    refused.http_status = 501
    assert _slug(lambda: _of(refused)) == "not-found"


def test_another_failure_keeps_its_problem() -> None:
    assert _slug(lambda: _of(network("down"))) == "network"
