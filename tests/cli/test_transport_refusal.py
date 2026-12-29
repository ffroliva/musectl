"""A command the chosen transport cannot run is refused before anything is sent."""

from dataclasses import replace

import pytest

from musectl.cli import run
from musectl.domain.media import Generated
from tests.adapters.fake_muse import make_vp8l
from tests.conftest import SAMPLE_MP3

BROWSER_ONLY = [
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


class Direct:
    """The engine without a browser."""

    def __init__(self, media: bytes) -> None:
        self.media, self.turns = media, []

    async def generate(self, turn):
        self.turns.append(turn)
        return Generated(self.media)


@pytest.mark.parametrize(
    ("argv", "media"),
    [
        (["voice", "tts", "hello", "--voice", "Helio"], SAMPLE_MP3),
        (["image", "t2i", "a fox"], make_vp8l(1152, 648)),
    ],
    ids=["voice", "image"],
)
@pytest.mark.parametrize("transport", ["auto", "noise"])
def test_speech_and_images_leave_the_browser_only_when_asked(
    deps, gateway, argv, media, transport, tmp_path
):
    gateway.media = media
    direct = Direct(media)
    argv = ["--transport", transport, *argv, "--out-dir", str(tmp_path)]
    assert run(argv, replace(deps, generator=direct)) == 0
    used, unused = (direct, gateway) if transport == "noise" else (gateway, direct)
    assert len(used.turns) == 1
    assert unused.turns == []


def test_noise_without_that_engine_is_refused(deps, gateway):
    assert run(["--transport", "noise", "image", "t2i", "a fox"], deps) == 2
    assert gateway.turns == []
