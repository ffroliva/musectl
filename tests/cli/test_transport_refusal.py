"""A command the chosen transport cannot run is refused before anything is sent."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from musectl.adapters.browser.gateway import PlaywrightGateway
from musectl.adapters.history_sqlite import SqliteHistory
from musectl.adapters.session_store import SessionStore
from musectl.cli import Deps, run
from musectl.domain.history import RunOutcome, RunStart
from musectl.domain.media import Generated, MediaKind, Turn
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


VOICE = ["voice", "tts", "hello", "--voice", "Helio"]
IMAGE = ["image", "t2i", "a fox"]
VIDEO = ["video", "t2v", "a fox"]
every_kind = pytest.mark.parametrize(
    ("argv", "media"),
    [
        (VOICE, SAMPLE_MP3),
        (IMAGE, make_vp8l(1152, 648)),
        (VIDEO, mp4(720, 1280) + box(b"mdat", b"frame")),
    ],
    ids=["voice", "image", "video"],
)


@pytest.fixture(params=["flag", "environment"])
def noise(request, monkeypatch) -> list[str]:
    """The options that ask for Noise, by the flag or by the setting."""
    if request.param == "flag":
        return ["--transport", "noise"]
    monkeypatch.setenv("MUSECTL_TRANSPORT", "noise")
    return []


def record_limit(history) -> None:
    """A video that ended at a limit, as the last run of this profile."""
    history.finish(
        history.start(RunStart("video t2v", MediaKind.VIDEO, "earlier", "cli")),
        RunOutcome(
            "fail",
            "quota-exhausted",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            1.0,
            None,
            None,
        ),
    )


@every_kind
@pytest.mark.parametrize("transport", ["auto", "browser", "noise"])
def test_generation_leaves_the_browser_only_when_asked(
    deps, gateway, usage_reads, argv, media, transport, tmp_path
):
    gateway.media = media
    direct = Direct(media)
    argv = ["--transport", transport, *argv, "--out-dir", str(tmp_path)]
    assert run(argv, replace(deps, generator=direct)) == 0
    used, unused = (direct, gateway) if transport == "noise" else (gateway, direct)
    assert len(used.turns) == 1
    assert unused.turns == []
    assert usage_reads == []


@every_kind
def test_noise_without_that_engine_is_refused(
    deps, gateway, usage_reads, locks, noise, argv, media, capsys
):
    deps = replace(deps, lock=locks)
    assert run([*noise, *argv, "--json"], deps) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#invalid-input")
    assert gateway.turns == usage_reads == []
    assert locks.taken == 0


@every_kind
def test_noise_refuses_cost_before_the_lock(
    deps, gateway, usage_reads, locks, noise, argv, media, tmp_path, capsys
):
    direct = Direct(media)
    deps = replace(deps, generator=direct, lock=locks)
    argv = [*noise, *argv, "--cost", "--out-dir", str(tmp_path / "out"), "--json"]
    assert run(argv, deps) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#invalid-input")
    assert "--cost" in error["detail"]
    assert direct.turns == gateway.turns == usage_reads == []
    assert deps.history.runs(1, False) == []
    assert locks.taken == 0
    assert not (tmp_path / "out").exists()


@every_kind
def test_noise_after_a_recorded_limit_reads_no_usage(
    deps, gateway, usage_reads, locks, noise, argv, media, tmp_path, capsys
):
    direct = Direct(media)
    deps = replace(deps, generator=direct, lock=locks)
    record_limit(deps.history)
    before = deps.history.runs(10, False)
    argv = [*noise, *argv, "--repeat", "--out-dir", str(tmp_path), "--json"]
    assert run(argv, deps) == 47
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#quota-exhausted")
    assert "MUSECTL_HISTORY" not in error["remediation"]
    assert direct.turns == gateway.turns == usage_reads == []
    assert deps.history.runs(10, False) == before
    assert locks.taken == 1


@every_kind
@pytest.mark.parametrize("damage", ["off", "corrupt"])
def test_noise_needs_a_readable_history(
    deps, gateway, usage_reads, locks, noise, argv, media, damage, tmp_path, capsys
):
    path = tmp_path / "history.db"
    if damage == "corrupt":
        path.write_text("not sqlite")
    history = SqliteHistory(path, "off" if damage == "off" else "store")
    direct = Direct(media)
    deps = replace(deps, generator=direct, history=history, lock=locks)
    # --repeat skips the duplicate guard, which would refuse the damaged file first.
    argv = [*noise, *argv, "--repeat", "--out-dir", str(tmp_path / "out"), "--json"]
    assert run(argv, deps) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#invalid-input")
    assert "history" in error["detail"]
    assert str(tmp_path) not in error["detail"]
    assert direct.turns == gateway.turns == usage_reads == []
    assert locks.taken == 1
    assert path.exists() == (damage == "corrupt")


@every_kind
@pytest.mark.parametrize("transport", ["auto", "browser"])
def test_the_browser_keeps_cost_and_history_off(
    deps, gateway, usage_reads, argv, media, transport, tmp_path
):
    gateway.media = media
    history = SqliteHistory(tmp_path / "history.db", "off")
    deps = replace(deps, generator=Direct(media), history=history)
    argv = ["--transport", transport, *argv, "--cost", "--out-dir", str(tmp_path)]
    assert run(argv, deps) == 0
    assert len(gateway.turns) == 1
    assert len(usage_reads) == 2


@pytest.fixture
def starts(monkeypatch) -> list[str]:
    """The browser starts asked of the real gateway; none of them happens."""
    asked: list[str] = []

    def start():
        asked.append("start")
        raise RuntimeError("the browser was started")

    monkeypatch.setattr("musectl.adapters.browser.navigation.async_playwright", start)
    return asked


def real_browser(deps, tmp_path: Path, media) -> Deps:
    store = SessionStore(tmp_path / "profile")
    store.save({"cookies": []})
    return replace(deps, gateway=PlaywrightGateway(store), generator=Direct(media))


@every_kind
@pytest.mark.parametrize(("option", "code"), [("--cost", 2), ("--repeat", 47)])
def test_noise_never_starts_the_real_browser(
    deps, starts, noise, argv, media, option, code, tmp_path
):
    record_limit(deps.history)
    deps = real_browser(deps, tmp_path, media)
    argv = [*argv, option, "--out-dir", str(tmp_path)]
    assert run([*noise, *argv], deps) == code
    assert starts == []
    assert run(["--transport", "browser", *argv], deps) == 1  # the control
    assert starts != []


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
        [*VOICE, "--chat", "new"],
        [*IMAGE, "--chat", "new"],
        ["image", "i2i", "fox", "--ref", "frame.png"],
        ["image", "i2i", "fox", "--ref", "missing.png"],
        [*VIDEO, "--chat", "new"],
        ["video", "i2v", "frame.png"],
        ["video", "i2v", "frame.png", "--initial-frame", "extra.png"],
        ["video", "i2v", "frame.png", "move", "--initial-frame", "extra.png"],
        ["video", "r2v", "fox", "--ref", "frame.png"],
    ],
)
@pytest.mark.parametrize("engine", [True, False])
def test_noise_refuses_unsupported_options_before_io(
    deps, gateway, usage_reads, locks, noise, monkeypatch, args, engine, tmp_path
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "frame.png").touch()
    for module in ("image", "video"):
        monkeypatch.setattr(
            f"musectl.cli.{module}.read_image", lambda _: pytest.fail("read image")
        )
    direct = Direct(mp4(720, 1280))
    argv = [*noise, *args, "--out-dir", str(tmp_path / "out")]
    deps = replace(deps, generator=direct if engine else None, lock=locks)
    assert run(argv, deps) == 2
    assert direct.turns == gateway.turns == deps.history.runs(1, False) == []
    assert usage_reads == []
    assert locks.taken == 0
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(("option", "code"), [(None, 0), ("--cost", 2)])
def test_noise_checks_its_options_before_the_timing_model(
    deps, gateway, noise, option, code, tmp_path
):
    calls: list[str] = []

    class Aligner:
        def check(self):
            calls.append("check")

        def align(self, audio):
            calls.append("align")
            return 1000, "en", [("hello", 0.1, 0.4)]

    direct = Direct(SAMPLE_MP3)
    target = tmp_path / "hello.mp3"
    argv = [*noise, *VOICE, "--timings", "--out-file", str(target)]
    deps = replace(deps, generator=direct, word_aligner=Aligner())
    assert run([*argv, option] if option else argv, deps) == code
    accepted = option is None
    assert calls == (["check", "align"] if accepted else [])
    assert (tmp_path / "hello.mp3.words.json").exists() is accepted
    assert len(direct.turns) == accepted
    assert gateway.turns == []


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
