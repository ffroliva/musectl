"""Explicitly opted-in commands against muse.ai; never run by the default suite."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from musectl import configurator
from musectl.adapters.noise.connection import HatchConnection, StreamHandle
from musectl.adapters.noise.mapping import Effect
from musectl.adapters.noise.wire import AppRequest
from musectl.adapters.profiles import profile_dir
from musectl.adapters.session_store import SESSION_DOMAINS, keep_session_domains
from musectl.cli import run
from musectl.configurator import default_deps
from musectl.domain.inspect import inspect
from musectl.domain.media import MediaKind, audio_format
from musectl.domain.settings import SETTINGS
from tests.e2e.task_restore import pause_and_resume


def covers(*commands: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        function.__e2e_commands__ = commands  # type: ignore[attr-defined]
        return function

    return decorate


@pytest.fixture(autouse=True, scope="session")
def isolated_session_home(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[None]:
    """Keep live auth commands away from the owner's normal session."""
    live_home = tmp_path_factory.mktemp("musectl-live-home")
    try:
        if reuses_session():
            # Resolve the name before switching to the empty home.
            name = configurator.profile()
            saved = profile_dir(configurator.home(), name) / "session.json"
            if not saved.is_file():
                pytest.fail(
                    "no saved session to reuse; run musectl auth login", pytrace=False
                )
            target = profile_dir(live_home, name)
            target.mkdir()
            shutil.copy2(saved, target)
        with pytest.MonkeyPatch.context() as env:
            env.setenv("MUSECTL_HOME", str(live_home))
            yield
    finally:
        shutil.rmtree(live_home, ignore_errors=True)


@pytest.fixture(scope="session")
def login_state(isolated_session_home: None) -> dict[str, bool]:
    return {"logged_in": reuses_session()}


@pytest.fixture
def signed_in(login_state: dict[str, bool]) -> None:
    if not login_state["logged_in"]:
        pytest.skip("requires successful auth login in this run")
    assert has_live_session(), "the signed-in session disappeared"


def has_live_session() -> bool:
    return (configurator.profile_home() / "session.json").is_file()


def reuses_session() -> bool:
    return os.environ.get("MUSECTL_LIVE_REUSE_SESSION") == "1"


def invoke(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> tuple[int, dict[str, Any]]:
    __tracebackhide__ = True  # argv can hold a real id
    code = run([*argv, "--json"], default_deps)
    captured = capsys.readouterr()
    assert captured.err == ""
    return code, json.loads(captured.out)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("feed show")
def test_feed_show_offline(capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["feed", "show"], capsys)
    assert code == 0
    assert set(body) == {"items"}


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("library list")
@pytest.mark.parametrize(
    "view", ["images", "videos", "audio", "documents", "spaces", "podcasts"]
)
@pytest.mark.usefixtures("signed_in")
def test_library_list_live(view: str, capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["library", "list", "--view", view], capsys)
    if not has_live_session() and view != "podcasts":
        assert code in (2, 3)
        return
    if view == "podcasts":
        assert code == 2
        assert body["error"]["type"].endswith("#invalid-input")
    else:
        assert code == 0
        assert set(body) == {"items", "truncated"}


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("files ls")
@pytest.mark.usefixtures("signed_in")
def test_files_ls_live(capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["files", "ls"], capsys)
    if not has_live_session():
        assert code in (2, 3)
        return
    assert code == 0
    assert set(body) == {"files"}


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("files get")
@pytest.mark.usefixtures("signed_in")
def test_files_get_live(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, listed = invoke(["files", "ls", "workspace"], capsys)
    if not has_live_session():
        assert code in (2, 3)
        return
    assert code == 0
    files = [entry for entry in listed["files"] if entry["kind"] == "file"]
    if not files:
        pytest.skip("the workspace has no files")
    code, result = invoke(
        ["files", "get", files[0]["path"], "-o", str(tmp_path)], capsys
    )
    assert code == 0
    assert result["saved"] or result["skipped"]


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("library get")
@pytest.mark.usefixtures("signed_in")
def test_library_get_live(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, listed = invoke(
        ["library", "list", "--view", "images", "--limit", "1"], capsys
    )
    if not has_live_session():
        assert code in (2, 3)
        return
    assert code == 0
    if not listed["items"]:
        pytest.skip("the account has no library image")
    item_id = listed["items"][0]["id"]
    code, result = invoke(
        ["library", "get", item_id, "--view", "images", "-o", str(tmp_path)], capsys
    )
    assert code == 0
    assert result["saved"]


@pytest.mark.e2e
@pytest.mark.e2e_auth
@covers("auth login")
def test_auth_login(
    capsys: pytest.CaptureFixture[str], login_state: dict[str, bool]
) -> None:
    if reuses_session():
        pytest.skip("this run reuses a saved session")
    code = run(["auth", "login", "--json"], default_deps)
    # Set first: a finding below must not waste the sign-in of the whole run.
    login_state["logged_in"] = code == 0 and has_live_session()
    captured = capsys.readouterr()
    assert code == 0
    body = json.loads(captured.out)
    assert set(body) == {
        "status",
        "profile",
        "logged_in",
        "cookie_domains_kept",
        "cookie_domains_dropped",
    }
    assert {k: body[k] for k in ("status", "logged_in")} == {
        "status": "ok",
        "logged_in": True,
    }
    # Re-filtering the reported names keeps exactly the kept ones.
    names = body["cookie_domains_kept"] + body["cookie_domains_dropped"]
    state = {"cookies": [{"domain": name} for name in names], "origins": []}
    _, kept, dropped = keep_session_domains(state, SESSION_DOMAINS)
    assert body["cookie_domains_kept"]
    assert (kept, dropped) == (
        body["cookie_domains_kept"],
        body["cookie_domains_dropped"],
    )
    assert has_live_session()
    assert captured.err == ""


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("feed sync")
@pytest.mark.usefixtures("signed_in")
def test_feed_sync(capsys: pytest.CaptureFixture[str]) -> None:
    if has_live_session():
        code, body = invoke(["feed", "sync"], capsys)
        assert code == 0
        assert set(body) == {"new", "updated", "total"}
    else:
        code, _ = invoke(["feed", "sync"], capsys)
        assert code in (2, 3)


@pytest.mark.e2e
@pytest.mark.e2e_auth
@pytest.mark.e2e_free
@covers("auth status")
def test_auth_status(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, body = invoke(["auth", "status"], capsys)
    if has_live_session():
        assert code == 0
        assert body.pop("transport") in ("noise", "browser")
        assert body.pop("profile")
        assert body == {"status": "ok", "logged_in": True}
    else:
        assert code == 3
        assert body["status"] == "fail"
        assert body["error"]["exit_code"] == 3
        assert body["error"]["type"].endswith("#not-logged-in")


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("history list")
def test_history_list_is_offline(capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["history", "list"], capsys)
    assert code == 0
    assert isinstance(body["runs"], list)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("history show")
def test_history_show_returns_a_record_or_refuses(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, listed = invoke(["history", "list", "--limit", "1"], capsys)
    run_id = listed["runs"][0]["id"] if listed["runs"] else 1
    code, body = invoke(["history", "show", str(run_id)], capsys)
    if listed["runs"]:
        assert (code, body["schema"]) == (0, "generation-record/1")
    else:
        assert (code, body["status"]) == (2, "fail")


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("auth list", "auth use")
def test_auth_use_chooses_a_profile_that_auth_list_shows(
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = Path(os.environ["MUSECTL_HOME"])
    (home / "profile_e2e-spare").mkdir(parents=True)
    try:
        code, body = invoke(["auth", "list"], capsys)
        assert code == 0
        assert "e2e-spare" in [p["name"] for p in body["profiles"]]
        code, body = invoke(["auth", "use", "e2e-spare"], capsys)
        assert (code, body["profile"]) == (0, "e2e-spare")
        code, body = invoke(["auth", "list"], capsys)
        assert body["current"] == "e2e-spare"
    finally:
        run(["config", "unset", "MUSECTL_PROFILE"], default_deps)
        capsys.readouterr()
        shutil.rmtree(home / "profile_e2e-spare")


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("history clear")
def test_history_clear_is_offline(capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["history", "clear", "--yes"], capsys)
    assert code == 0
    assert isinstance(body["cleared"], int)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("telemetry status", "telemetry show", "telemetry on", "telemetry off")
def test_telemetry_is_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "telemetry-home"))
    code, body = invoke(["telemetry", "status"], capsys)
    assert code == 0
    assert isinstance(body["enabled"], bool)
    assert isinstance(body["weeks_stored"], int)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("config set", "config get", "config unset", "config list", "config path")
def test_config_is_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "config-home"))
    monkeypatch.delenv("MUSECTL_HISTORY", raising=False)
    code, body = invoke(["config", "set", "MUSECTL_HISTORY", "off"], capsys)
    assert code == 0
    assert body["value"] == "off"
    assert invoke(["config", "get", "MUSECTL_HISTORY"], capsys)[1]["effective"] == "off"
    assert invoke(["config", "path"], capsys)[1]["path"].endswith(".env")
    listed = invoke(["config", "list", "--all"], capsys)[1]["settings"]
    assert [row["key"] for row in listed] == list(SETTINGS)
    assert invoke(["config", "unset", "MUSECTL_HISTORY"], capsys)[1]["removed"] is True


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("credits")
@pytest.mark.usefixtures("signed_in")
def test_credits(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, body = invoke(["credits"], capsys)
    if has_live_session():
        assert code == 0
        assert isinstance(body["plan"], str)
        assert isinstance(body["percent_used"], (int, float))
    else:
        assert code == 3
        assert body["status"] == "fail"
        assert body["error"]["exit_code"] == 3


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("settings show")
@pytest.mark.usefixtures("signed_in")
def test_settings_show(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, body = invoke(["settings", "show"], capsys)
    if has_live_session():
        assert code == 0
        assert body["unread"] == []
    else:
        assert code == 3
        assert body["error"]["exit_code"] == 3


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("settings set")
@pytest.mark.usefixtures("signed_in")
@pytest.mark.parametrize(
    ("name", "first", "second"),
    [("theme", "Blue", "Green"), ("voice", "Aria", "Helio")],
)
def test_settings_set_changes_one_setting_and_sets_it_back(
    name: str, first: str, second: str, capsys: pytest.CaptureFixture[str]
) -> None:
    if not has_live_session():
        code, body = invoke(["settings", "set", name, first], capsys)
        assert (code, body["error"]["exit_code"]) == (3, 3)
        return
    old = invoke(["settings", "show"], capsys)[1][name]
    assert old is not None
    new = second if old == first else first
    try:
        code, body = invoke(["settings", "set", name, new], capsys)
        assert (code, body["old"], body["changed"]) == (0, old, True)
    finally:
        assert invoke(["settings", "set", name, old], capsys)[0] == 0


@pytest.mark.e2e
@pytest.mark.e2e_free
def test_voice_tts_rejects_missing_text(capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["voice", "tts"], capsys)
    assert code == 2
    assert body["status"] == "fail"
    assert body["error"]["exit_code"] == 2


@pytest.mark.e2e
@pytest.mark.e2e_free
def test_voice_tts_refuses_a_chat_no_id_can_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = ["voice", "tts", "Hello.", "--voice", "Calming Shawl", "--chat", "a/b"]
    code, body = invoke(argv, capsys)
    assert code == 2
    assert body["error"]["type"].endswith("#invalid-input")


@pytest.mark.e2e
@pytest.mark.e2e_voice
@pytest.mark.usefixtures("signed_in")
@covers("voice tts")
def test_voice_tts_live_in_a_new_side_chat_then_the_same_one(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    argv = ["voice", "tts", "A side chat sample.", "--voice", "Calming Shawl"]
    code, body = invoke([*argv, "--chat", "new", "--out-dir", str(tmp_path)], capsys)
    assert code == 0, body.get("error")
    chat = body["chat"]
    assert isinstance(chat, str)
    code, listing = invoke(["chat", "list"], capsys)
    assert code == 0, body.get("error")
    assert {"id": chat, "primary": False}.items() <= next(
        row for row in listing["conversations"] if row["id"] == chat
    ).items()
    code, body = invoke([*argv, "--chat", chat, "--out-dir", str(tmp_path)], capsys)
    assert code == 0, body.get("error")
    assert body["chat"] == chat


@pytest.mark.e2e
@pytest.mark.e2e_voice
@pytest.mark.usefixtures("signed_in")
@covers("voice tts")
def test_voice_tts_live_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    target = tmp_path / "speech.mp3"
    script = tmp_path / "script.txt"
    script.write_text("A short live verification sample.\n", encoding="utf-8")
    code, body = invoke(
        [
            "voice",
            "tts",
            "--text-file",
            str(script),
            "--voice",
            "Calming Shawl",
            "--out-file",
            str(target),
        ],
        capsys,
    )
    assert code == 0, body.get("error")
    assert body["status"] == "ok"
    assert body["format"] == "mp3"
    assert body["path"] == str(target)
    data = target.read_bytes()
    assert audio_format(data) == "mp3"
    assert body["bytes"] == len(data)


@pytest.mark.e2e
@pytest.mark.e2e_voice
@pytest.mark.usefixtures("signed_in")
@covers("voice tts")
def test_voice_tts_live_without_a_browser(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    target = tmp_path / "speech.mp3"
    argv = ["--transport", "noise", "voice", "tts", "A clip without a browser."]
    argv += ["--voice", "Calming Shawl", "--out-file", str(target)]
    code, body = invoke(argv, capsys)
    assert code == 0, body.get("error")
    assert audio_format(target.read_bytes()) == "mp3"


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("voice timings-model")
def test_voice_timings_model_live(capsys: pytest.CaptureFixture[str]) -> None:
    """Downloads about 148 MB from the model host, unless it is already there."""
    code = run(["voice", "timings-model", "--json"], default_deps)
    assert code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ok"


@pytest.mark.e2e
@pytest.mark.e2e_voice
@pytest.mark.usefixtures("signed_in")
@covers("voice tts")
def test_voice_tts_live_timings(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Needs the extra and the model; without them the run is refused unsent."""
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    target = tmp_path / "speech.mp3"
    argv = ["voice", "tts", "A short live verification sample."]
    argv += ["--voice", "Calming Shawl", "--out-file", str(target), "--timings"]
    code, body = invoke(argv, capsys)
    assert code == 0, body.get("error")
    sidecar = json.loads(Path(body["timings_path"]).read_text(encoding="utf-8"))
    assert sidecar["schema"] == "words/1"
    assert len(sidecar["words"]) == 5


@pytest.mark.e2e
@pytest.mark.e2e_image
@pytest.mark.usefixtures("signed_in")
@covers("image t2i")
def test_image_t2i_live_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    target = tmp_path / "image"
    code, body = invoke(
        [
            "image",
            "t2i",
            "A small blue ceramic bowl on a white table",
            "--out-file",
            str(target),
        ],
        capsys,
    )
    assert code == 0, body.get("error")
    assert body["status"] == "ok"
    # Muse chooses the format, so the name has no suffix and takes the one of the result.
    saved = Path(body["path"])
    assert saved.with_suffix("") == target
    data = saved.read_bytes()
    info = inspect(MediaKind.IMAGE, data)
    assert info is not None
    assert body["format"] == info.format
    assert body["bytes"] == len(data)


@pytest.mark.e2e
@pytest.mark.e2e_free
def test_image_i2i_rejects_missing_reference(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, body = invoke(["image", "i2i", "edit the picture"], capsys)
    assert code == 2
    assert body["status"] == "fail"
    assert body["error"]["exit_code"] == 2


@pytest.mark.e2e
@pytest.mark.e2e_image
@pytest.mark.usefixtures("signed_in")
@covers("image i2i")
def test_image_i2i_live_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, reference_image: Path
) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    target = tmp_path / "edited"
    code, body = invoke(
        [
            "image",
            "i2i",
            "Add a small blue flower",
            "--ref",
            str(reference_image),
            "--out-file",
            str(target),
        ],
        capsys,
    )
    assert code == 0, body.get("error")
    assert body["status"] == "ok"
    # Muse chooses the format, so the name has no suffix and takes the one of the result.
    saved = Path(body["path"])
    assert saved.with_suffix("") == target
    data = saved.read_bytes()
    info = inspect(MediaKind.IMAGE, data)
    assert info is not None
    assert body["format"] == info.format
    assert body["bytes"] == len(data)


@pytest.mark.e2e
@pytest.mark.e2e_video
@pytest.mark.usefixtures("signed_in")
@covers("video t2v")
def test_video_t2v_live_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    target = tmp_path / "clip.mp4"
    code, body = invoke(
        [
            "video",
            "t2v",
            "A paper kite drifting over a grassy field",
            "--out-file",
            str(target),
        ],
        capsys,
    )
    assert code == 0, body.get("error")
    assert body["status"] == "ok"
    assert body["format"] == "mp4"
    assert body["path"] == str(target)
    data = target.read_bytes()
    assert data[4:8] == b"ftyp"
    assert body["bytes"] == len(data)


@pytest.mark.e2e
@pytest.mark.e2e_video
@pytest.mark.skipif(
    os.environ.get("MUSECTL_LIVE_NOISE_VIDEO") != "1",
    reason="direct video requires a separate quota opt-in",
)
@pytest.mark.usefixtures("signed_in")
@covers("video t2v")
def test_video_t2v_live_without_a_browser(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_browser() -> None:
        pytest.fail("direct video attempted to start Playwright")

    send = HatchConnection.send
    sent = False

    async def send_once(
        connection: HatchConnection, request: AppRequest, effect: Effect
    ) -> StreamHandle:
        nonlocal sent
        if effect is Effect.SPEND:
            if sent:
                pytest.fail("direct video attempted a second submission")
            sent = True
        return await send(connection, request, effect)

    monkeypatch.setattr(
        "musectl.adapters.browser.navigation.async_playwright", no_browser
    )
    monkeypatch.setattr(HatchConnection, "send", send_once)
    target = tmp_path / "direct.mp4"
    prompt = f"A toy sailboat with a flag numbered {uuid.uuid4().hex[:8]} on a pond"
    code, body = invoke(
        ["--transport", "noise", "video", "t2v", prompt, "--out-file", str(target)],
        capsys,
    )
    assert code == 0
    assert sent
    assert body["status"] == "ok"
    assert body["path"] == str(target)
    data = target.read_bytes()
    info = inspect(MediaKind.VIDEO, data)
    assert info is not None
    assert body["format"] == info.format == "mp4"
    assert body["bytes"] == len(data)


@pytest.mark.e2e
@pytest.mark.e2e_free
def test_video_i2v_rejects_missing_image(capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["video", "i2v"], capsys)
    assert code == 2
    assert body["status"] == "fail"
    assert body["error"]["exit_code"] == 2


@pytest.mark.e2e
@pytest.mark.e2e_video
@pytest.mark.usefixtures("signed_in")
@covers("video i2v")
def test_video_i2v_live_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, reference_image: Path
) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    target = tmp_path / "animated.mp4"
    code, body = invoke(
        [
            "video",
            "i2v",
            str(reference_image),
            "A slow camera move",
            "--out-file",
            str(target),
        ],
        capsys,
    )
    assert code == 0, body.get("error")
    assert body["status"] == "ok"
    assert body["format"] == "mp4"
    assert body["path"] == str(target)
    data = target.read_bytes()
    assert data[4:8] == b"ftyp"
    assert body["bytes"] == len(data)


@pytest.mark.e2e
@pytest.mark.e2e_free
def test_video_r2v_rejects_missing_reference(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, body = invoke(["video", "r2v", "A short clip"], capsys)
    assert code == 2
    assert body["status"] == "fail"
    assert body["error"]["exit_code"] == 2


@pytest.mark.e2e
@pytest.mark.e2e_video
@pytest.mark.usefixtures("signed_in")
@covers("video r2v")
def test_video_r2v_live_file(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, reference_image: Path
) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    target = tmp_path / "referenced.mp4"
    code, body = invoke(
        [
            "video",
            "r2v",
            "A short clip featuring the reference",
            "--ref",
            str(reference_image),
            "--out-file",
            str(target),
        ],
        capsys,
    )
    assert code == 0, body.get("error")
    assert body["status"] == "ok"
    assert body["format"] == "mp4"
    assert body["path"] == str(target)
    data = target.read_bytes()
    assert data[4:8] == b"ftyp"
    assert body["bytes"] == len(data)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("docs")
def test_docs_live_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["docs"], capsys)
    assert code == 0
    assert body["status"] == "ok"
    assert {topic["topic"] for topic in body["topics"]} >= {
        "usage",
        "authentication",
        "problems",
    }


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("demo")
def test_demo_saves_each_sample(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for kind in ("voice", "image", "video"):
        code, body = invoke(["demo", kind, "--out-dir", str(tmp_path)], capsys)
        assert code == 0
        assert body["sample"] is True
        assert Path(body["path"]).stat().st_size == body["bytes"]


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("mcp setup")
def test_mcp_setup_entry_starts_a_server(tmp_path: Path) -> None:
    """The entry that setup writes starts a server; only a temporary config is touched."""
    import asyncio
    import subprocess
    import sys
    import tomllib

    from mcp import Client, StdioServerParameters

    command = "import sys; from musectl.cli import main; sys.exit(main())"
    env = {**os.environ, "CODEX_HOME": str(tmp_path / "codex")}
    subprocess.run(
        [sys.executable, "-c", command, "mcp", "setup", "--target", "codex"],
        env=env,
        check=True,
    )
    config = tomllib.loads((tmp_path / "codex" / "config.toml").read_text("utf-8"))
    entry = config["mcp_servers"]["musectl"]
    assert entry["command"] == "uvx"
    assert entry["args"][0] == "musectl"
    # This checkout's interpreter stands in for uvx, which would fetch the published version.
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", command, *entry["args"][1:], "--no-spend", "--root", str(tmp_path)],
        env=env,
    )

    async def names() -> set[str]:
        async with Client(params) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    assert "musectl_auth_status" in asyncio.run(names())


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("mcp run")
@pytest.mark.usefixtures("signed_in")
def test_mcp_run_live_read_tools(tmp_path: Path) -> None:
    import asyncio
    import sys

    from mcp import Client, StdioServerParameters

    command = "import sys; from musectl.cli import main; sys.exit(main())"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-c", command, "mcp", "run", "--no-spend", "--root", str(tmp_path)],
        env=dict(os.environ),
    )

    async def call() -> list[Any]:
        async with Client(params) as client:
            return [
                await client.call_tool(name, {})
                for name in ("musectl_auth_status", "musectl_get_credits")
            ]

    status, credits = asyncio.run(call())
    if has_live_session():
        body = dict(status.structured_content or {})
        assert body.pop("transport") in ("noise", "browser")
        assert body.pop("profile")
        assert body == {"status": "ok", "logged_in": True}
        assert isinstance(credits.structured_content["plan"], str)
    else:
        for result in (status, credits):
            assert result.is_error
            assert result.structured_content["error"]["exit_code"] == 3


@pytest.mark.e2e
@pytest.mark.e2e_auth
@pytest.mark.e2e_free
@covers("auth logout")
def test_auth_logout(capsys: pytest.CaptureFixture[str]) -> None:
    had_session = has_live_session()
    code, body = invoke(["auth", "logout", "--yes"], capsys)
    assert code == 0
    assert body.pop("profile")
    assert body == {"status": "ok", "removed": had_session}
    code, body = invoke(["auth", "status"], capsys)
    assert code == 3
    assert body["error"]["exit_code"] == 3


@pytest.fixture
def reference_image() -> Path:
    """A real picture: muse.ai gave no result for a 1x1 pixel reference."""
    return Path(__file__).resolve().parents[2] / "docs" / "assets" / "social.png"


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("auth status")
@pytest.mark.usefixtures("signed_in")
def test_noise_ping_live(capsys: pytest.CaptureFixture[str]) -> None:
    code = run(["--transport", "noise", "auth", "status", "--json"], default_deps)
    captured = capsys.readouterr()
    body = json.loads(captured.out)
    if has_live_session():
        assert code == 0
        assert body["transport"] == "noise"
    else:
        assert code in (2, 3)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("chat list")
@pytest.mark.usefixtures("signed_in")
def test_chat_list_live(capsys: pytest.CaptureFixture[str]) -> None:
    code = run(["--transport", "noise", "chat", "list", "--json"], default_deps)
    body = json.loads(capsys.readouterr().out)
    if has_live_session():
        assert code == 0
        assert isinstance(body["conversations"], list)
        for item in body["conversations"]:
            assert set(item) == {
                "id",
                "title",
                "updated_at",
                "primary",
                "pinned",
                "unread",
            }
    else:
        assert code in (2, 3)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("chat list", "chat show")
@pytest.mark.usefixtures("signed_in")
def test_main_chat_read_by_its_id_is_cached_once_live(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = run(["--transport", "noise", "chat", "list", "--json"], default_deps)
    rows = json.loads(capsys.readouterr().out).get("conversations", [])
    main_ids = [r["id"] for r in rows if r["primary"] and r["id"]]
    assert code == 0
    if not main_ids:
        pytest.skip("the account has no main chat ID")
    shown = run(
        ["--transport", "noise", "chat", "show", main_ids[0], "--limit", "5", "--json"],
        default_deps,
    )
    capsys.readouterr()
    assert shown == 0
    assert run(["chat", "list", "--cached", "--json"], default_deps) == 0
    cached = json.loads(capsys.readouterr().out)["conversations"]
    assert [r["id"] for r in cached].count(main_ids[0]) == 0
    assert [r["id"] for r in cached].count(None) == 1


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("voice custom create", "voice custom list", "voice custom delete")
def test_a_voice_is_saved_and_forgotten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from datetime import UTC, datetime

    from musectl.adapters.voice_store import JsonVoiceStore
    from musectl.domain.voice import Voice, VoiceCatalog

    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    helio = Voice("avocado_v2:h", "Helio", "Masculine", "American", "Dramatic", "deep")
    catalog = VoiceCatalog(datetime.now(UTC), (helio,))
    JsonVoiceStore(tmp_path / "voices.json").save(catalog)
    assert (
        invoke(["voice", "custom", "create", "Marcus", "--voice", "Helio"], capsys)[0]
        == 0
    )
    code, body = invoke(["voice", "custom", "list"], capsys)
    assert code == 0
    assert [v["name"] for v in body["voices"]] == ["Marcus"]
    assert invoke(["voice", "custom", "delete", "Marcus"], capsys)[0] == 0


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("voice list")
@pytest.mark.usefixtures("signed_in")
def test_voice_list_live(capsys: pytest.CaptureFixture[str]) -> None:
    code = run(["voice", "list", "--refresh", "--limit", "5", "--json"], default_deps)
    body = json.loads(capsys.readouterr().out)
    if has_live_session():
        assert code == 0
        assert body["catalog"] > 1000
        assert set(body["voices"][0]) == {
            "id",
            "name",
            "gender",
            "accent",
            "tone",
            "description",
        }
        assert all(v["id"].startswith("avocado_v2:") for v in body["voices"])
    else:
        assert code in (2, 3)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("chat media")
@pytest.mark.usefixtures("signed_in")
def test_chat_media_live(capsys: pytest.CaptureFixture[str]) -> None:
    code = run(
        ["--transport", "noise", "chat", "media", "--list", "--json"],
        default_deps,
    )
    body = json.loads(capsys.readouterr().out)
    if has_live_session():
        assert code == 0
        assert set(body) == {
            "media",
            "saved",
            "skipped",
            "conflicts",
            "failed",
            "unknown",
            "truncated",
            "stopped",
            "remaining",
        }
        assert isinstance(body["media"], list)
    else:
        assert code in (2, 3)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("chat show", "chat sync")
@pytest.mark.usefixtures("signed_in")
def test_chat_show_live(capsys: pytest.CaptureFixture[str]) -> None:
    code = run(
        ["--transport", "noise", "chat", "show", "--limit", "5", "--json"],
        default_deps,
    )
    body = json.loads(capsys.readouterr().out)
    if has_live_session():
        assert code == 0
        assert set(body) == {"conversation", "messages", "cursor"}
        assert set(body["cursor"]) == {"chat_event_seq", "last_message_id"}
        synced = run(["--transport", "noise", "chat", "sync", "--json"], default_deps)
        assert synced == 0
        assert set(json.loads(capsys.readouterr().out)) == {
            "conversation",
            "messages_saved",
            "removed",
            "cursor",
        }
    else:
        assert code in (2, 3)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("search")
@pytest.mark.usefixtures("signed_in")
def test_search_live_on_muse(capsys: pytest.CaptureFixture[str]) -> None:
    code = run(["search", "the", "--live", "--limit", "3", "--json"], default_deps)
    hits = json.loads(capsys.readouterr().out)["hits"]
    assert code == 0
    assert 1 <= len(hits) <= 3
    assert all(hit["conversation_id"] and hit["message_id"] for hit in hits)


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("search")
@pytest.mark.usefixtures("signed_in")
def test_search_live(capsys: pytest.CaptureFixture[str]) -> None:
    code = run(["search", "the", "--limit", "5", "--json"], default_deps)
    body = json.loads(capsys.readouterr().out)
    assert code == 0
    assert set(body) == {"hits", "cached_chats"}
    for hit in body["hits"]:
        assert set(hit) == {
            "conversation_id",
            "conversation_title",
            "message_id",
            "role",
            "created_at",
            "snippet",
            "media_kinds",
            "removed",
        }


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("chat sync")
@pytest.mark.usefixtures("signed_in")
def test_chat_sync_all_live(capsys: pytest.CaptureFixture[str]) -> None:
    code = run(
        ["--transport", "noise", "chat", "sync", "--all", "--max-chats", "3", "--json"],
        default_deps,
    )
    body = json.loads(capsys.readouterr().out)
    if has_live_session():
        assert code == 0
        assert set(body) == {
            "synced",
            "unchanged",
            "failed",
            "remaining",
            "messages_saved",
            "stopped",
        }
        assert body["synced"] + body["failed"] <= 3
        assert isinstance(body["unchanged"], int)
        assert body["unchanged"] >= 0
    else:
        assert code in (2, 3)


@pytest.mark.e2e
@covers("chat send")
@pytest.mark.usefixtures("signed_in")
def test_chat_send_live(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    if not has_live_session():
        pytest.fail("run auth login first with MUSECTL_LIVE=1 and -s", pytrace=False)
    message = tmp_path / "message.txt"
    message.write_text("Reply with one word.\nThe word is ok.\n", encoding="utf-8")
    code, body = invoke(
        ["chat", "send", "--text-file", str(message), "--chat", "new"], capsys
    )
    assert code == 0, body.get("error")
    assert body["status"] == "ok"
    assert isinstance(body["reply"], str)
    assert body["reply"].strip()
    assert isinstance(body["elapsed_seconds"], (int, float))


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("voice tts")
def test_no_spend_refuses_generation_with_repeat_flag_without_spending(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MUSECTL_NO_SPEND", "true")
    code, body = invoke(
        ["voice", "tts", "Hello.", "--voice", "Calming Shawl", "--repeat"], capsys
    )
    assert code == 2
    assert body["error"]["type"].endswith("#spend-limit")


_GOAL = {"id", "title", "status", "summary", "description", "last_activity_at"}
_TASK = {
    "id",
    "title",
    "mode",
    "enabled",
    "pausable",
    "schedule_key",
    "cadence",
    "timezone",
    "next_run_at",
}
_RUN = {
    "id",
    "task_id",
    "status",
    "trigger_reason",
    "scheduled_for",
    "result_summary",
    "error_text",
}
_CONNECTOR = {
    "id",
    "name",
    "state",
    "needs_reauth",
    "supports_multiple_accounts",
    "is_custom",
    "management_kind",
    "description",
}
_TASK_STATED = {"mode", "enabled", "cadence", "timezone"}
_CONNECTOR_STATED = {"name", "state", "supports_multiple_accounts"}


def _live_items(
    argv: list[str],
    key: str,
    fields: set[str],
    stated: set[str],
    capsys: pytest.CaptureFixture[str],
) -> list[dict[str, Any]]:
    """The listed items; ``stated`` are fields that every item had when measured."""
    __tracebackhide__ = True  # argv can hold a real id
    code, body = invoke(argv, capsys)
    assert code == 0
    assert set(body) == {key} | ({"truncated"} if key == "goals" else set())
    if key == "goals":
        told = isinstance(body["truncated"], bool)
        assert told
    # Only field names are compared, so a failure prints no account data.
    assert {name for item in body[key] for name in item} <= fields
    # Named here, because Muse's own key may have changed and then reads as null.
    unknown = {name for item in body[key] for name in stated if item[name] is None}
    assert unknown == set()
    return body[key]


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("approvals list")
@pytest.mark.usefixtures("signed_in")
def test_approvals_live(capsys: pytest.CaptureFixture[str]) -> None:
    code, body = invoke(["approvals", "list"], capsys)
    assert code == 0
    assert set(body) == {"approvals", "left_out"}
    names = {name for item in body["approvals"] for name in item}
    assert names <= {"id", "title", "question", "why", "requested_at", "expires_at"}


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("goals list", "goals show")
@pytest.mark.usefixtures("signed_in")
def test_goals_live(capsys: pytest.CaptureFixture[str]) -> None:
    goals = _live_items(["goals", "list"], "goals", _GOAL, {"title", "status"}, capsys)
    if not goals:
        pytest.skip("the account has no goal")
    code, shown = invoke(["goals", "show", goals[0]["id"]], capsys)
    assert code == 0
    assert set(shown) == _GOAL
    same = shown["id"] == goals[0]["id"]
    assert same


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("tasks list", "tasks runs")
@pytest.mark.usefixtures("signed_in")
def test_tasks_live(capsys: pytest.CaptureFixture[str]) -> None:
    tasks = _live_items(["tasks", "list"], "tasks", _TASK, _TASK_STATED, capsys)
    runs = _live_items(
        ["tasks", "runs", "--limit", "5"], "runs", _RUN, {"task_id", "status"}, capsys
    )
    limited = len(runs) <= 5
    assert limited
    if not tasks:
        pytest.skip("the account has no scheduled task")
    argv = ["tasks", "runs", "--task", tasks[0]["id"]]
    own = _live_items(argv, "runs", _RUN, {"task_id", "status"}, capsys)
    filtered = all(run["task_id"] == tasks[0]["id"] for run in own)
    assert filtered


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("tasks pause", "tasks resume")
@pytest.mark.usefixtures("signed_in")
def test_tasks_pause_and_resume_live(capsys: pytest.CaptureFixture[str]) -> None:
    """Pauses one enabled task and resumes it, so the account ends as it began."""
    tasks = _live_items(["tasks", "list"], "tasks", _TASK, {"enabled"}, capsys)
    # A task that is off stays off: resuming it could start a run.
    usable = [t for t in tasks if t["enabled"] is True and t["pausable"] is True]
    if not usable:
        pytest.skip("the account has no enabled task that Muse calls pausable")
    pause_and_resume(
        lambda argv: invoke(argv, capsys), usable[0]["id"], lambda: time.sleep(5)
    )


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("chat delete")
@pytest.mark.usefixtures("signed_in")
def test_chat_delete_live(capsys: pytest.CaptureFixture[str]) -> None:
    """Deletes for good the one chat its owner names; it never picks a chat itself."""
    chat = os.environ.get("MUSECTL_LIVE_DELETE_CHAT")
    if not chat:
        pytest.skip("MUSECTL_LIVE_DELETE_CHAT names no chat to delete")
    code, done = invoke(["chat", "delete", chat, "--yes"], capsys)
    deleted = (code, done.get("deleted")) == (0, True)
    assert deleted


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("connectors list", "connectors show")
@pytest.mark.usefixtures("signed_in")
def test_connectors_live(capsys: pytest.CaptureFixture[str]) -> None:
    every = _live_items(
        ["connectors", "list"], "connectors", _CONNECTOR, _CONNECTOR_STATED, capsys
    )
    argv = ["connectors", "list", "--connected"]
    connected = _live_items(argv, "connectors", _CONNECTOR, _CONNECTOR_STATED, capsys)
    fewer = len(connected) <= len(every)
    assert fewer
    if not every:
        pytest.skip("Muse lists no connector")
    several = [c for c in every if c["supports_multiple_accounts"]]
    for entry in [every[0], *several[:1]]:
        code, shown = invoke(["connectors", "show", entry["id"]], capsys)
        assert code == 0
        assert set(shown) == _CONNECTOR | {"accounts", "accounts_unreadable"}
        readable = not shown["accounts_unreadable"]
        assert readable
        same = shown["id"] == entry["id"]
        assert same


@pytest.mark.e2e
@pytest.mark.e2e_free
@covers("update")
def test_update_upgrades_an_older_release(tmp_path: Path) -> None:
    """Upgrades 0.4.0 in temporary folders; the installed musectl is not touched."""
    import subprocess

    env = {
        **os.environ,
        "UV_TOOL_DIR": str(tmp_path / "tools"),
        "UV_TOOL_BIN_DIR": str(tmp_path / "bin"),
        "PLAYWRIGHT_BROWSERS_PATH": str(tmp_path / "browsers"),
        "MUSECTL_HOME": str(tmp_path / "home"),
    }
    subprocess.run(["uv", "tool", "install", "musectl==0.4.0"], env=env, check=True)
    tool = tmp_path / "tools" / "musectl"
    # A pinned install stays pinned, so the older release drops its pin.
    receipt = tool / "uv-receipt.toml"
    pinned = receipt.read_text(encoding="utf-8")
    assert ', specifier = "==0.4.0"' in pinned
    receipt.write_text(pinned.replace(', specifier = "==0.4.0"', ""), encoding="utf-8")
    # This checkout's code, started by the older install's short name: on Windows uv
    # cannot replace a launcher that is running.
    source = Path(__file__).resolve().parents[2] / "src"
    done = subprocess.run(
        [
            shutil.which("mctl", path=env["UV_TOOL_BIN_DIR"]) or "mctl",
            "update",
            "--json",
        ],
        env={**env, "PYTHONPATH": str(source)},
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    )
    body = json.loads(done.stdout)
    assert body["status"] == "ok"
    assert body["from"] == "0.4.0"
    assert body["to"] != "0.4.0"
    assert body["updated"] is True
    assert any((tmp_path / "browsers").glob("chromium-*"))
    for name in ("mctl", "musectl"):
        launcher = shutil.which(name, path=env["UV_TOOL_BIN_DIR"])
        assert launcher, f"the update removed {name}"
        shown = subprocess.run(
            [launcher, "--version"], env=env, capture_output=True, text=True, check=True
        )
        assert shown.stdout.strip() == f"musectl {body['to']}"
