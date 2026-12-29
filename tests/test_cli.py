import io
import json
import sys
from dataclasses import replace

import pytest

from musectl.cli import run
from musectl.domain.account_settings import parse_account_settings
from musectl.domain.problem import not_logged_in
from musectl.domain.usage import Usage


def test_credits_prints_the_usage_and_exits_zero(deps, capsys):
    assert run(["credits"], deps) == 0

    out = capsys.readouterr().out
    assert "Muse Free" in out
    assert "1% used" in out
    assert "1B tokens left" in out


def test_credits_without_topup_label_prints_none(deps, gateway, capsys):
    read_usage = gateway.read_usage

    async def no_topup() -> Usage:
        return replace(await read_usage(), topup_label=None)

    gateway.read_usage = no_topup
    assert run(["credits"], deps) == 0

    assert "Additional tokens: none" in capsys.readouterr().out


def test_credits_json_is_machine_readable(deps, capsys):
    assert run(["credits", "--json"], deps) == 0

    data = json.loads(capsys.readouterr().out)
    assert data["plan"] == "Muse Free"
    assert data["resets_at"] == "2026-06-01T00:00:00+00:00"


def test_a_problem_goes_to_stderr_and_sets_its_exit_code(deps, gateway, capsys):
    gateway.error = not_logged_in("no saved session")

    assert run(["credits"], deps) == 3

    captured = capsys.readouterr()
    assert captured.out == ""
    problem = json.loads(captured.err)
    assert problem["type"].endswith("#not-logged-in")
    assert problem["retryable"] is False
    assert "auth login" in problem["remediation"]


def test_with_json_a_problem_is_a_fail_envelope_on_stdout(deps, gateway, capsys):
    gateway.error = not_logged_in("no saved session")

    assert run(["credits", "--json"], deps) == 3

    body = json.loads(capsys.readouterr().out)
    assert body["status"] == "fail"
    assert body["error"]["exit_code"] == 3


def test_an_unexpected_error_reports_only_its_class_name(deps, gateway, capsys):
    gateway.error = RuntimeError("wss://vm/noise?auth_token=secret")

    assert run(["credits", "--json"], deps) == 1

    out = capsys.readouterr().out
    assert "secret" not in out
    assert json.loads(out)["error"]["detail"] == "RuntimeError"


def test_ctrl_c_exits_130(deps, gateway):
    gateway.error = KeyboardInterrupt()

    assert run(["credits"], deps) == 130


def test_ctrl_c_with_json_prints_one_object(deps, gateway, capsys):
    gateway.error = KeyboardInterrupt()

    assert run(["credits", "--json"], deps) == 130

    captured = capsys.readouterr()
    assert captured.err == ""
    body = json.loads(captured.out)
    assert body["status"] == "fail"
    assert body["error"]["type"].endswith("#interrupted")
    assert body["error"]["status"] == 499
    assert body["error"]["exit_code"] == 130
    assert body["error"]["retryable"] is False
    assert "chat" in body["error"]["remediation"]


@pytest.mark.parametrize("argv", [[], ["nonsense"]])
def test_a_wrong_command_line_exits_2(deps, argv):
    with pytest.raises(SystemExit) as exc:
        run(argv, deps)

    assert exc.value.code == 2


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["credits", "--json", "--nope"], "unrecognized arguments: --nope"),
        (["video", "t2v", "x", "--aspect", "1:1", "--json"], "invalid choice"),
        (["--json"], "required: command"),
    ],
)
def test_with_json_a_wrong_command_line_is_a_fail_envelope(
    argv, message, deps, gateway, capsys
):
    assert run(argv, deps) == 2

    captured = capsys.readouterr()
    body = json.loads(captured.out)
    assert body["status"] == "fail"
    assert body["error"]["type"].endswith("#invalid-input")
    assert message in body["error"]["detail"]
    assert captured.err == ""
    assert gateway.turns == []


def test_a_path_outside_the_console_code_page_still_prints(deps, tmp_path, monkeypatch):
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="")
    monkeypatch.setattr(out, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys, "stdout", out)
    target = tmp_path / "日本" / "clip.mp3"
    argv = ["voice", "tts", "Hello.", "--voice", "Helio", "--out-file", str(target)]

    assert run(argv, deps) == 0

    out.flush()
    assert b"clip.mp3" in out.buffer.getvalue()  # type: ignore[attr-defined]
    assert target.is_file()


def test_settings_show_prints_one_line_per_value(deps, gateway, capsys):
    async def read_account_settings():
        return parse_account_settings(
            {
                "Browser": {"buttons": ["Visit websites, Ask"]},
                "Data controls": {
                    "switches": [["Help improve our AI models", "false"]]
                },
            }
        )

    gateway.read_account_settings = read_account_settings
    assert run(["settings", "show"], deps) == 0
    lines = [" ".join(line.split()) for line in capsys.readouterr().out.splitlines()]
    assert {"theme: unread", "improve_models: off"} <= set(lines)
    assert "browser.visit_websites: Ask" in lines


@pytest.mark.parametrize(
    ("argv", "old", "line"),
    [
        (["theme", "pink"], "Blue", "theme: Blue -> Pink"),
        (["theme", "blue"], "Blue", "theme is already Blue"),
        (["live_avatar", "off"], True, "live_avatar: on -> off"),
    ],
)
def test_settings_set_prints_the_change(deps, gateway, capsys, argv, old, line):
    async def change_account_setting(change):
        return old

    gateway.change_account_setting = change_account_setting
    assert run(["settings", "set", *argv], deps) == 0
    assert capsys.readouterr().out.strip() == line
