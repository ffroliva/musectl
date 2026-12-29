import pytest

from musectl.domain.problem import MuseProblem
from musectl.domain.settings import (
    SETTINGS,
    check_settable,
    check_value,
    invalid_reason,
    lookup,
    suggest,
)


def test_the_keys_are_the_environment_variable_names() -> None:
    assert list(SETTINGS) == [
        "MUSECTL_TRANSPORT",
        "MUSECTL_HISTORY",
        "MUSECTL_HOME",
        "MUSECTL_PROFILE",
        "MUSECTL_MAX_GENERATIONS",
        "MUSECTL_NO_SPEND",
        "MUSECTL_TELEMETRY",
        "MUSECTL_MCP_SPEND",
        "MUSECTL_MCP_NO_CONTENT_READS",
    ]
    assert SETTINGS["MUSECTL_TRANSPORT"].default == "auto"
    assert SETTINGS["MUSECTL_HISTORY"].default == "store"


def test_lookup_ignores_case() -> None:
    assert lookup("musectl_history") is SETTINGS["MUSECTL_HISTORY"]
    assert lookup("nothing") is None


@pytest.mark.parametrize(
    ("name", "hint"),
    [
        ("transport", "MUSECTL_TRANSPORT"),
        ("MUSECTL_HISTROY", "MUSECTL_HISTORY"),
        ("zzz", None),
    ],
)
def test_suggest(name: str, hint: str | None) -> None:
    assert suggest(name) == hint


@pytest.mark.parametrize(
    ("key", "value", "bad"),
    [
        ("MUSECTL_TRANSPORT", "noise", False),
        ("MUSECTL_TRANSPORT", "carrier", True),
        ("MUSECTL_HISTORY", "redacted", False),
        ("MUSECTL_HISTORY", "on", True),
        ("MUSECTL_HOME", "/some/where", False),
        ("MUSECTL_HOME", " ", True),
        ("MUSECTL_MAX_GENERATIONS", "5", False),
        ("MUSECTL_MAX_GENERATIONS", "0", True),
        ("MUSECTL_MAX_GENERATIONS", "ten", True),
        ("MUSECTL_NO_SPEND", "YES", False),
        ("MUSECTL_NO_SPEND", "false", False),
        ("MUSECTL_NO_SPEND", "maybe", True),
    ],
)
def test_invalid_reason(key: str, value: str, bad: bool) -> None:
    assert (invalid_reason(SETTINGS[key], value) is not None) is bad


def test_check_value_lists_the_allowed_values() -> None:
    with pytest.raises(MuseProblem, match="auto, noise, browser"):
        check_value(SETTINGS["MUSECTL_TRANSPORT"], "carrier")
    check_value(SETTINGS["MUSECTL_TRANSPORT"], "auto")


@pytest.mark.parametrize(
    ("name", "local", "message"),
    [
        ("colour", False, "unknown key COLOUR"),
        ("transport", False, "did you mean MUSECTL_TRANSPORT"),
        ("MUSECTL_TELEMETRY", False, "musectl telemetry on|off"),
        ("MUSECTL_MCP_SPEND", False, "environment"),
        ("MUSECTL_MCP_NO_CONTENT_READS", False, "environment"),
        ("MUSECTL_HOME", False, "--local"),
    ],
)
def test_check_settable_refuses(name: str, local: bool, message: str) -> None:
    with pytest.raises(MuseProblem, match=message) as raised:
        check_settable(name, local=local)
    assert raised.value.problem.exit_code == 2


def test_the_home_is_settable_locally() -> None:
    assert check_settable("musectl_home", local=True).key == "MUSECTL_HOME"
