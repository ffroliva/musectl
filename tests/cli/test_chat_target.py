"""``--chat`` on every command that generates media."""

import json
from pathlib import Path

import pytest

from musectl.cli import run
from musectl.domain.conversation import ChatChoice, ConversationId
from tests.adapters.fake_muse import make_mp4, make_vp8l
from tests.conftest import SAMPLE_MP3

AUDIO = SAMPLE_MP3
IMAGE = make_vp8l(1152, 648)
VIDEO = make_mp4()

# (argv with FRAME for a picture path, the media the fake Muse returns)
COMMANDS = [
    (["voice", "tts", "Hello.", "--voice", "Helio"], AUDIO),
    (["image", "t2i", "a fox"], IMAGE),
    (["image", "i2i", "make it blue", "--ref", "FRAME"], IMAGE),
    (["video", "t2v", "a fox"], VIDEO),
    (["video", "i2v", "FRAME"], VIDEO),
    (["video", "r2v", "they dance", "--ref", "FRAME"], VIDEO),
]
IDS = [" ".join(argv[:2]) for argv, _ in COMMANDS]


@pytest.fixture
def frame(tmp_path: Path) -> Path:
    path = tmp_path / "frame.webp"
    path.write_bytes(IMAGE)
    return path


def _argv(argv: list[str], frame: Path, tmp_path: Path) -> list[str]:
    argv = [str(frame) if part == "FRAME" else part for part in argv]
    return [*argv, "--out-dir", str(tmp_path / "out")]


@pytest.mark.parametrize(("argv", "media"), COMMANDS, ids=IDS)
def test_without_chat_the_prompt_goes_to_the_main_chat(
    argv, media, deps, gateway, capsys, frame, tmp_path
) -> None:
    gateway.media = media
    assert run([*_argv(argv, frame, tmp_path), "--json"], deps) == 0
    assert gateway.turns[0].chat is ChatChoice.MAIN
    assert json.loads(capsys.readouterr().out)["chat"] == "main"


@pytest.mark.parametrize(("argv", "media"), COMMANDS, ids=IDS)
def test_chat_new_reports_the_side_chat_it_made(
    argv, media, deps, gateway, capsys, frame, tmp_path
) -> None:
    gateway.media, gateway.chat = media, ConversationId("side-1")
    command = [*_argv(argv, frame, tmp_path), "--chat", "new"]
    assert run([*command, "--json"], deps) == 0
    assert gateway.turns[0].chat is ChatChoice.NEW
    assert json.loads(capsys.readouterr().out)["chat"] == "side-1"
    assert run(command, deps) == 0
    assert capsys.readouterr().out.endswith("\nChat: side-1\n")


@pytest.mark.parametrize(("argv", "media"), COMMANDS, ids=IDS)
def test_chat_id_sends_the_prompt_to_that_chat(
    argv, media, deps, gateway, capsys, frame, tmp_path
) -> None:
    gateway.media, gateway.chat = media, ConversationId("side-0")
    command = [*_argv(argv, frame, tmp_path), "--chat", "side-0", "--json"]
    assert run(command, deps) == 0
    assert gateway.turns[0].chat == ConversationId("side-0")
    assert json.loads(capsys.readouterr().out)["chat"] == "side-0"


def test_new_chat_whose_id_was_not_shown_says_where_to_find_it(
    deps, gateway, capsys, tmp_path
) -> None:
    argv = ["voice", "tts", "Hello.", "--voice", "Helio", "--chat", "new"]
    assert run([*argv, "--out-dir", str(tmp_path), "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["chat"] is None
    assert run([*argv, "--out-dir", str(tmp_path)], deps) == 0
    assert "Chat: unknown; see `musectl chat list`" in capsys.readouterr().out


@pytest.mark.parametrize(("argv", "media"), COMMANDS, ids=IDS)
def test_a_chat_no_id_can_name_is_refused_before_sending(
    argv, media, deps, gateway, capsys, frame, tmp_path
) -> None:
    assert run([*_argv(argv, frame, tmp_path), "--chat", "a/b"], deps) == 2
    assert gateway.turns == []
    assert "--chat takes main, new or a conversation id" in capsys.readouterr().err
