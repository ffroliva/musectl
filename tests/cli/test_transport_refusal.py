"""A command the chosen transport cannot run is refused before anything is sent."""

import pytest

from musectl.cli import run

BROWSER_ONLY = [
    ["voice", "tts", "hello", "--voice", "Helio"],
    ["image", "t2i", "a fox"],
    ["video", "t2v", "a fox"],
    ["chat", "send", "hello"],
    ["credits"],
    ["settings", "show"],
    ["settings", "set", "theme", "Blue"],
    ["auth", "login"],
]


@pytest.mark.parametrize("argv", BROWSER_ONLY, ids=lambda a: " ".join(a))
def test_noise_transport_is_refused_with_nothing_sent(deps, gateway, argv, tmp_path):
    gateway.error = RuntimeError("the gateway was reached")
    extra = (
        ["--out-dir", str(tmp_path)] if argv[0] in ("voice", "image", "video") else []
    )
    assert run(["--transport", "noise", *argv, *extra], deps) == 2
    assert gateway.turns == []
    assert gateway.messages == []
    assert gateway.logins == []


@pytest.mark.parametrize("argv", [["credits"], ["auth", "login"]])
def test_browser_transport_still_runs_browser_commands(deps, argv):
    assert run(["--transport", "browser", *argv], deps) == 0
