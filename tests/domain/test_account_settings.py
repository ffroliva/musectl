"""Raw dialog values become settings; anything unexpected is unread, never guessed."""

import pytest

from musectl.domain.account_settings import parse_account_settings
from musectl.domain.problem import MuseProblem

PAIRS = [["auto_allow", False], ["always_ask", True]] * 2


@pytest.mark.parametrize(
    ("section", "raw", "name"),
    [
        ("General", {"checked": []}, "theme"),
        ("General", {"checked": ["Blue", "Pink"]}, "theme"),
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
    settings = parse_account_settings({section: raw})
    assert name in settings.unread


def test_no_section_at_all_is_page_changed() -> None:
    with pytest.raises(MuseProblem, match="section"):
        parse_account_settings({})
