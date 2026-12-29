"""A command the chosen transport cannot run is refused before anything is sent."""

import json
from dataclasses import replace

import pytest

from musectl.cli import run
from musectl.domain.media import Generated, Turn
from musectl.domain.problem import (
    NO_SESSION_DETAIL,
    network,
    not_logged_in,
    quota_exhausted,
)
from tests.adapters.fake_muse import make_vp8l
from tests.cli.test_video import box, mp4
from tests.conftest import SAMPLE_MP3

BROWSER_ONLY = [
    ["chat", "send", "hello"],
    ["credits"],
    ["settings", "show"],
    ["settings", "set", "theme", "Blue"],
    ["auth", "login"],
]


@pytest.mark.parametrize("argv", BROWSER_ONLY, ids=lambda a: " ".join(a))
def test_noise_transport_is_refused_with_nothing_sent(deps, gateway, argv):
    gateway.error = RuntimeError("the gateway was reached")
    assert run(["--transport", "noise", *argv], deps) == 2
    assert gateway.turns == []
    assert gateway.messages == []
    assert gateway.logins == []


@pytest.mark.parametrize("argv", [["credits"], ["auth", "login"]])
def test_browser_transport_still_runs_browser_commands(deps, argv):
    assert run(["--transport", "browser", *argv], deps) == 0


class Direct:
    """The engine without a browser."""

    def __init__(self, media: bytes | Exception) -> None:
        self.media = media
        self.turns: list[Turn] = []

    async def generate(self, turn: Turn) -> Generated:
        self.turns.append(turn)
        if isinstance(self.media, Exception):
            raise self.media
        return Generated(self.media)


@pytest.mark.parametrize(
    ("argv", "media"),
    [
        (["voice", "tts", "hello", "--voice", "Helio"], SAMPLE_MP3),
        (["image", "t2i", "a fox"], make_vp8l(1152, 648)),
        (["video", "t2v", "a fox"], mp4(720, 1280) + box(b"mdat", b"frame")),
    ],
    ids=["voice", "image", "video"],
)
@pytest.mark.parametrize("transport", ["auto", "noise"])
def test_generation_leaves_the_browser_only_when_asked(
    deps, gateway, argv, media, transport, tmp_path
):
    gateway.media = media
    direct = Direct(media)
    argv = ["--transport", transport, *argv, "--out-dir", str(tmp_path)]
    assert run(argv, replace(deps, generator=direct)) == 0
    used, unused = (direct, gateway) if transport == "noise" else (gateway, direct)
    assert len(used.turns) == 1
    assert unused.turns == []


@pytest.mark.parametrize("command", [["image", "t2i"], ["video", "t2v"]])
def test_noise_without_that_engine_is_refused(deps, gateway, command):
    assert run(["--transport", "noise", *command, "a fox"], deps) == 2
    assert gateway.turns == []


def test_noise_video_from_environment_preserves_aspect_and_result(
    deps, gateway, monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("MUSECTL_TRANSPORT", "noise")
    monkeypatch.setattr(gateway, "read_usage", pytest.fail)
    clip = mp4(720, 1280) + box(b"mdat", b"frame")
    direct = Direct(clip)
    target = tmp_path / "clip.mp4"
    argv = [
        "video",
        "t2v",
        "a fox",
        "--aspect",
        "9:16",
        "--out-file",
        str(target),
        "--json",
    ]
    assert run(argv, replace(deps, generator=direct)) == 0
    data = json.loads(capsys.readouterr().out)
    assert (data["width"], data["height"], data["format"]) == (720, 1280, "mp4")
    assert target.read_bytes() == clip
    (turn,) = direct.turns
    assert turn.prompt == "Generate a video, aspect ratio 9:16: a fox"
    assert gateway.turns == []


@pytest.mark.parametrize(
    "args",
    [
        ["t2v", "fox", "--chat", "new"],
        ["t2v", "fox", "--cost"],
        ["i2v", "frame.png"],
        ["i2v", "frame.png", "--initial-frame", "extra.png"],
        ["r2v", "fox", "--ref", "frame.png"],
    ],
)
def test_noise_video_refuses_unsupported_options_before_io(
    deps, gateway, monkeypatch, args, tmp_path
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "frame.png").touch()
    monkeypatch.setattr(gateway, "read_usage", pytest.fail)
    monkeypatch.setattr(
        "musectl.cli.video.read_image", lambda _: pytest.fail("read image")
    )
    direct = Direct(mp4(720, 1280))
    argv = ["--transport", "noise", "video", *args, "--out-dir", str(tmp_path)]
    assert run(argv, replace(deps, generator=direct)) == 2
    assert direct.turns == gateway.turns == deps.history.runs(1, False) == []


def test_auto_browser_failure_never_retries_over_noise(deps, gateway, tmp_path):
    gateway.error = network("offline")
    direct = Direct(mp4(720, 1280))
    argv = ["video", "t2v", "fox", "--out-dir", str(tmp_path)]
    assert run(argv, replace(deps, generator=direct)) == 42
    assert len(gateway.turns) == 1
    assert direct.turns == []


@pytest.fixture
def direct_video(gateway, monkeypatch, tmp_path):
    monkeypatch.setattr(gateway, "read_usage", pytest.fail)
    monkeypatch.chdir(tmp_path)
    return ["--transport", "noise", "video", "t2v", "fox", "--json"]


@pytest.mark.parametrize("media", [b"wrong bytes", mp4(720, 1280)[:-1]])
def test_direct_video_failure_never_writes_invalid_bytes(
    deps, gateway, direct_video, tmp_path, capsys, media
):
    direct = Direct(media)
    assert run(direct_video, replace(deps, generator=direct)) == 43
    body = json.loads(capsys.readouterr().out)
    assert body["error"]["type"].endswith("#capture-failed")
    assert body["error"]["retryable"] is False
    assert body["record"]["spend"]["charged"] != "no"
    assert not list(tmp_path.iterdir())
    assert len(direct.turns) == 1
    assert gateway.turns == []


def test_noise_video_missing_or_expired_login_never_opens_browser(
    deps, gateway, direct_video, capsys
):
    direct = Direct(not_logged_in(NO_SESSION_DETAIL))
    assert run(direct_video, replace(deps, generator=direct)) == 3
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#not-logged-in")
    assert error["detail"] == NO_SESSION_DETAIL
    assert gateway.turns == gateway.logins == []


def test_noise_video_repeat_cannot_bypass_quota(deps, gateway, direct_video):
    direct = Direct(quota_exhausted("weekly limit reached"))
    deps = replace(deps, generator=direct)
    assert run(direct_video, deps) == 47
    assert run([*direct_video, "--repeat"], deps) == 47
    assert len(direct.turns) == 1
    assert gateway.turns == []
