"""Raw dialog values become settings; anything unexpected is unread, never guessed."""

import pytest

from musectl.domain.account_settings import parse_account_settings, section_is_read
from musectl.domain.problem import MuseProblem

PAIRS = [["auto_allow", False], ["always_ask", True]] * 2


@pytest.mark.parametrize(
    ("section", "raw", "name"),
    [
        ("General", {"checked": []}, "theme"),
        ("General", {"checked": ["Blue", "Pink"]}, "theme"),
        ("General", {"checked": ["Blue"], "pressed": ["Dark", "Light"]}, "mode"),
        ("General", {"checked": ["Blue"], "pressed": ["Sepia"]}, "mode"),
        ("Browser", {"buttons": ["Visit websites"]}, "browser.visit_websites"),
        ("Permissions", {"radios": PAIRS[:2]}, "connectors_permission"),
        ("Permissions", {"radios": PAIRS[:3]}, "web_access_permission"),
        ("Data controls", {"switches": [["Other", "true"]]}, "improve_models"),
        ("Voice and avatar", {"lines": ["Voice"], "switches": []}, "voice"),
        (
            "Voice and avatar",
            {"lines": ["Voice", "Show the live avatar in voice calls"], "switches": []},
            "voice",
        ),
    ],
)
def test_an_unexpected_value_is_unread(section, raw, name) -> None:
    # A readable value of another section: a result without one is no result.
    other = (
        {"Browser": {"buttons": ["Upload files, Ask"]}}
        if section != "Browser"
        else {"General": {"checked": ["Blue"]}}
    )
    assert name in parse_account_settings({**other, section: raw}).unread


@pytest.mark.parametrize("raw", [{}, {"General": {"checked": []}}])
def test_without_one_readable_value_it_is_page_changed(raw) -> None:
    with pytest.raises(MuseProblem, match="no value") as caught:
        parse_account_settings(raw)
    assert caught.value.problem.type.endswith("#page-changed")


def test_a_section_is_read_once_all_its_values_are() -> None:
    switch = ["Show the live avatar in voice calls", "true"]
    name = "Voice and avatar"
    assert not section_is_read(name, {"switches": [switch], "lines": [name]})
    assert section_is_read(name, {"switches": [switch], "lines": ["Voice", "Helio"]})
