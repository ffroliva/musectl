"""Raw dialog values become settings; anything unexpected is unread, never guessed."""

import pytest

from musectl.domain.account_settings import (
    CHANGEABLE,
    parse_account_settings,
    parse_change,
    section_is_read,
)
from musectl.domain.problem import MuseProblem

CONNECTORS = [
    ["Connector defaults", "auto_allow", False],
    ["Connector defaults", "always_ask", True],
]
WEB = [
    ["Web access defaults", "auto_allow", True],
    ["Web access defaults", "always_ask", False],
]


@pytest.mark.parametrize(
    ("section", "raw", "name"),
    [
        ("General", {"checked": []}, "theme"),
        ("General", {"checked": ["Blue", "Pink"]}, "theme"),
        ("General", {"checked": ["Teal"]}, "theme"),
        ("Browser", {"buttons": ["Visit websites"]}, "browser.visit_websites"),
        ("Permissions", {"radios": WEB}, "connectors_permission"),
        ("Permissions", {"radios": CONNECTORS + WEB[:1]}, "web_access_permission"),
        ("Data controls", {"switches": [["Other", "true"]]}, "improve_models"),
        ("Voice and avatar", {"lines": ["Voice"], "switches": []}, "voice"),
        (
            "Voice and avatar",
            {"lines": ["Voice", "Change voice"], "switches": []},
            "voice",
        ),
        (
            "Voice and avatar",
            {"lines": ["Voice", "Live avatar"], "switches": []},
            "voice",
        ),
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
    assert section_is_read(
        name, {"switches": [switch], "lines": ["Voice", "Helio", "Live avatar"]}
    )


def test_permissions_follow_their_heading_and_not_their_order() -> None:
    settings = parse_account_settings({"Permissions": {"radios": WEB + CONNECTORS}})
    assert settings.connectors_permission == "always_ask"
    assert settings.web_access_permission == "auto_allow"


@pytest.mark.parametrize(
    ("name", "text", "section", "value"),
    [
        ("theme", "match my AVATAR", "General", "Match my avatar"),
        ("live_avatar", "off", "Voice and avatar", False),
        ("live_avatar", "ON", "Voice and avatar", True),
        ("connectors_permission", "always_ask", "Permissions", "always_ask"),
        ("web_access_permission", "Auto_Allow", "Permissions", "auto_allow"),
        ("browser.upload_files", "deny", "Browser", "Deny"),
        ("voice", " Neighborly  Syrup ", "Voice and avatar", "Neighborly Syrup"),
    ],
)
def test_a_change_names_its_section_and_the_value_the_page_uses(
    name, text, section, value
) -> None:
    change = parse_change(name, text)
    assert (change.name, change.section, change.value) == (name, section, value)


@pytest.mark.parametrize("name", CHANGEABLE)
@pytest.mark.parametrize("text", ["", "Sepia", "true", "1"])
def test_a_value_the_setting_does_not_have_is_refused_with_the_choices(
    name, text
) -> None:
    with pytest.raises(MuseProblem) as caught:
        parse_change(name, text)
    assert caught.value.problem.type.endswith("#invalid-input")
    assert all(choice in caught.value.problem.detail for choice in CHANGEABLE[name])


@pytest.mark.parametrize(
    "name", ["browser.visit_websites", "improve_models", "browser", "plan", "mode"]
)
def test_a_setting_that_cannot_be_changed_is_refused(name) -> None:
    with pytest.raises(MuseProblem) as caught:
        parse_change(name, "on")
    assert caught.value.problem.type.endswith("#invalid-input")


@pytest.mark.parametrize("text", ["", "  ", "Aria\nB", "A\x1b[2J", "x" * 101])
def test_a_voice_that_cannot_be_a_name_is_refused(text) -> None:
    with pytest.raises(MuseProblem) as caught:
        parse_change("voice", text)
    assert caught.value.problem.type.endswith("#invalid-input")


@pytest.mark.parametrize("shown", ["Ask", "Custom, Ask"])
def test_a_browser_permission_has_its_value_without_the_custom_mark(shown) -> None:
    raw = {"Browser": {"buttons": [f"Upload files, {shown}"]}}
    settings = parse_account_settings(raw)
    assert settings.value("browser.upload_files") == "Ask"
    assert settings.value("browser.visit_websites") is None
    assert settings.browser["upload_files"] == shown
