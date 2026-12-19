from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from musectl.domain.problem import MuseProblem
from musectl.domain.usage import Usage, parse_usage

# Synthetic server-action response matching the muse.ai Settings shape.
CAPTURED = (
    '0:{"a":"$@1","q":"","i":false}\n'
    '1:{"success":true,"subscription":{"subscriptionType":"FREE","tier":'
    '{"tierId":"hatch_free","name":"Muse Free","tierCode":"HATCH_FREE",'
    '"isPaid":false,"rank":0},"usage":{"state":"METERED","percentUsed":1,'
    '"resetsAt":1780272000,"quotaStatus":"SUFFICIENT"},"statusSubtitle":'
    '"Weekly limit resets on Jun 1","usageRowLabel":"Free plan",'
    '"usageRowValueLabel":"1% used","topupBalance":5000000,'
    '"topupTotal":5000000,"topupRowLabel":"Additional tokens",'
    '"topupRowValueLabel":"0% used (1B tokens left)","topupEligible":true}}\n'
)


def test_reads_plan_and_weekly_usage():
    usage = parse_usage(CAPTURED)
    assert usage.plan == "Muse Free"
    assert usage.percent_used == 1
    assert usage.quota_status == "SUFFICIENT"
    assert usage.resets_at == datetime.fromtimestamp(1780272000, tz=UTC)
    with pytest.raises(FrozenInstanceError):
        usage.plan = "other"  # type: ignore[misc]


def test_reads_additional_tokens_as_muse_labels_them():
    usage = parse_usage(CAPTURED)
    assert usage.topup_label == "0% used (1B tokens left)"
    assert usage.topup_balance == 5_000_000
    assert usage.topup_total == 5_000_000


def test_account_without_topup_has_no_topup():
    payload = CAPTURED.replace('"topupBalance":5000000,', "").replace(
        '"topupTotal":5000000,', ""
    )
    payload = payload.replace('"topupRowValueLabel":"0% used (1B tokens left)",', "")
    usage = parse_usage(payload)
    assert usage.topup_label is None
    assert usage.topup_balance is None


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "no record separator here\n",
        '0:{"a":"$@1"}\n',
        '1:{"success":false,"error":"unauthenticated"}\n',
        "1:not json\n",
    ],
)
def test_payload_without_subscription_is_a_problem(payload):
    with pytest.raises(MuseProblem) as exc:
        parse_usage(payload)
    assert exc.value.problem.type.endswith("#usage-unavailable")
    assert exc.value.problem.status == 502
    assert (
        exc.value.problem.detail == "the Settings response had no subscription record"
    )


@pytest.mark.parametrize(
    "subscription",
    [
        "null",
        '{"tier":{"name":"Muse Free"}}',
        '{"tier":"Muse Free","usage":{}}',
        (
            '{"tier":{"name":"x"},"usage":{"percentUsed":1,"resetsAt":"soon",'
            '"quotaStatus":"SUFFICIENT"}}'
        ),
    ],
)
def test_subscription_of_another_shape_is_usage_unavailable(subscription):
    payload = f'1:{{"success":true,"subscription":{subscription}}}\n'
    with pytest.raises(MuseProblem) as exc:
        parse_usage(payload)
    assert exc.value.problem.type.endswith("#usage-unavailable")
    assert (
        exc.value.problem.detail
        == "the Settings response had a subscription of another shape"
    )


@pytest.mark.parametrize(
    ("percent", "status", "exhausted"),
    [
        (100, "EXHAUSTED", True),
        (140, "EXHAUSTED", True),
        (100, "SUFFICIENT", False),  # OKF-008: the top-up balance carries on
        (99, "EXHAUSTED", False),
        (100, None, False),  # no status says nothing
    ],
)
def test_the_quota_is_exhausted_only_at_100_percent_and_not_sufficient(
    percent, status, exhausted
):
    resets = datetime(2026, 6, 1, tzinfo=UTC)
    usage = Usage("Muse Free", percent, resets, status, None, None, None)

    assert usage.exhausted is exhausted
