import pytest

from musectl.domain.problem import MuseProblem
from musectl.domain.settings import SETTINGS, check


def test_the_keys_are_transport_and_history() -> None:
    assert {k: (s.env, s.default) for k, s in SETTINGS.items()} == {
        "transport": ("MUSECTL_TRANSPORT", "auto"),
        "history": ("MUSECTL_HISTORY", "store"),
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [("transport", "noise"), ("history", "off"), ("history", "redacted")],
)
def test_a_valid_pair_passes(key: str, value: str) -> None:
    check(key, value)


@pytest.mark.parametrize(
    ("key", "value", "listed"),
    [
        ("colour", "red", "transport, history"),
        ("transport", "carrier", "auto, noise, browser"),
    ],
)
def test_a_bad_pair_is_refused_and_lists_the_choices(
    key: str, value: str, listed: str
) -> None:
    with pytest.raises(MuseProblem) as raised:
        check(key, value)
    assert raised.value.problem.exit_code == 2
    assert listed in raised.value.problem.detail
