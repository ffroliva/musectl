import io
import json
from pathlib import Path

import pytest

from musectl.adapters.dotenv_file import read, write
from musectl.cli import run


@pytest.fixture(autouse=True)
def where(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    for name in (
        "MUSECTL_TRANSPORT",
        "MUSECTL_HISTORY",
        "MUSECTL_MAX_GENERATIONS",
        "MUSECTL_NO_SPEND",
        "MUSECTL_TELEMETRY",
        "DO_NOT_TRACK",
    ):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def call(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = run(argv, lambda: pytest.fail("offline command requested deps"))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_set_writes_the_home_file_and_get_prints_the_value_alone(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert call(["config", "set", "MUSECTL_TRANSPORT", "noise"], capsys) == (0, "", "")
    assert read(where / "home" / ".env") == {"MUSECTL_TRANSPORT": "noise"}
    assert call(["config", "get", "musectl_transport"], capsys) == (0, "noise\n", "")
    code, out, _ = call(["config", "get", "MUSECTL_TRANSPORT", "--show-origin"], capsys)
    assert (code, out) == (0, f"{where / 'home' / '.env'}\tnoise\n")


def test_local_writes_the_working_directory_and_warns_when_overridden(
    where: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    call(["config", "set", "MUSECTL_HISTORY", "off", "--local"], capsys)
    assert read(where / "work" / ".env") == {"MUSECTL_HISTORY": "off"}
    code, _, err = call(["config", "set", "MUSECTL_HISTORY", "store"], capsys)
    assert code == 0
    assert "takes precedence" in err
    monkeypatch.setenv("MUSECTL_HISTORY", "redacted")
    _, out, _ = call(["config", "get", "MUSECTL_HISTORY", "--show-origin"], capsys)
    assert out == "env\tredacted\n"


def test_get_with_no_value_exits_one_and_prints_nothing_but_json_reports_null(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert call(["config", "get", "MUSECTL_MCP_SPEND"], capsys) == (1, "", "")
    code, out, _ = call(["config", "get", "MUSECTL_MCP_SPEND", "--json"], capsys)
    row = json.loads(out)
    assert (code, row["effective"], row["origin"], row["state"]) == (
        0,
        None,
        "default",
        "unset",
    )
    assert call(["config", "get", "MUSECTL_HISTORY"], capsys)[1] == "store\n"


def test_list_shows_set_keys_unknown_keys_and_a_count(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    call(["config", "set", "MUSECTL_HISTORY", "off"], capsys)
    write(where / "work" / ".env", "MUSECTL_COLOUR", "red")
    _, out, _ = call(["config", "list"], capsys)
    assert out.splitlines()[0] == "MUSECTL_HISTORY=off"
    assert "unknown:" in out
    assert "MUSECTL_COLOUR" in out
    assert out.rstrip().endswith(
        "2 keys set, 1 unknown; 6 keys use their defaults (musectl config list --all)"
    )
    _, out, _ = call(["config", "list", "--all", "--show-origin"], capsys)
    assert f"{where / 'home' / '.env'}\tMUSECTL_HISTORY=off" in out
    assert "default\tMUSECTL_TRANSPORT=auto" in out
    assert out.rstrip().endswith("2 keys set, 1 unknown; 6 keys use their defaults")


def test_list_json_has_paths_settings_and_unknown(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    call(["config", "set", "MUSECTL_HISTORY", "off"], capsys)
    _, out, _ = call(["config", "list", "--json", "--show-origin"], capsys)
    body = json.loads(out)
    assert body["schema"] == 1
    assert body["paths"] == {
        "home": str(where / "home" / ".env"),
        "local": str(where / "work" / ".env"),
    }
    # MUSECTL_HOME is set in the environment by the fixture
    assert [s["key"] for s in body["settings"]] == ["MUSECTL_HISTORY", "MUSECTL_HOME"]
    assert body["unknown"] == []
    _, out, _ = call(["config", "list", "--json", "--all"], capsys)
    assert len(json.loads(out)["settings"]) == 8


def test_list_notes_an_ineffective_home_line_on_stderr(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(where / "home" / ".env", "MUSECTL_HOME", str(where / "x"))
    code, out, err = call(["config", "list"], capsys)
    assert code == 0
    assert "no effect from <home>/.env" in err
    assert out.startswith("MUSECTL_HOME=")


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["set", "colour", "red"], "unknown key COLOUR"),
        (["set", "transport", "noise"], "did you mean MUSECTL_TRANSPORT"),
        (
            ["set", "MUSECTL_TRANSPORT", "carrier"],
            "must be one of auto, noise, browser",
        ),
        (["set", "MUSECTL_TELEMETRY", "off"], "musectl telemetry on|off"),
        (["unset", "MUSECTL_TELEMETRY"], "musectl telemetry on|off"),
        (["set", "MUSECTL_MCP_SPEND", "yes"], "environment"),
        (["set", "MUSECTL_HOME", "/x"], "--env-file"),
        (["set", "MUSECTL_HOME", "/x", "--local"], "--env-file"),
        (["set", "MUSECTL_PROFILE", "a\nb", "--local"], "LF"),
        (["set", "MUSECTL_PROFILE", "${X}", "--local"], "NAME"),
        (["set", "MUSECTL_HISTORY"], "no value"),
        (["set", "MUSECTL_HISTORY", "off", "--stdin"], "not both"),
        (["get", "colour"], "unknown key"),
        (["unset", "colour"], "unknown key"),
    ],
)
def test_refusals_exit_two_and_write_nothing(
    argv: list[str], message: str, where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = call(["config", *argv], capsys)
    assert code == 2
    assert message in err
    assert not (where / "home" / ".env").exists()
    assert not (where / "work" / ".env").exists()


def test_a_value_starting_with_a_dash_needs_the_double_dash(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as refused:
        call(["config", "set", "MUSECTL_PROFILE", "-x", "--local"], capsys)
    assert refused.value.code == 2
    assert (
        call(["config", "set", "MUSECTL_PROFILE", "--local", "--", "-x"], capsys)[0]
        == 0
    )
    assert read(where / "work" / ".env") == {"MUSECTL_PROFILE": "-x"}


def test_stdin_supplies_the_value(
    where: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Stdin:
        def __init__(self, data: bytes) -> None:
            self.buffer = io.BytesIO(data)

    monkeypatch.setattr("sys.stdin", Stdin(b"redacted\r\n"))
    assert call(["config", "set", "MUSECTL_HISTORY", "--stdin"], capsys)[0] == 0
    assert read(where / "home" / ".env") == {"MUSECTL_HISTORY": "redacted"}
    monkeypatch.setattr("sys.stdin", Stdin(b"\n"))
    code, _, err = call(["config", "set", "MUSECTL_HISTORY", "--stdin"], capsys)
    assert code == 2
    assert "sent no value" in err
    monkeypatch.setattr("sys.stdin", Stdin(b"\xff"))
    assert call(["config", "set", "MUSECTL_HISTORY", "--stdin"], capsys)[0] == 2


def test_a_terminal_prompts_for_the_value(
    where: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Tty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr("sys.stdin", Tty())
    monkeypatch.setattr("builtins.input", lambda _prompt: "off")
    assert call(["config", "set", "MUSECTL_HISTORY"], capsys)[0] == 0
    assert read(where / "home" / ".env") == {"MUSECTL_HISTORY": "off"}


def test_unset_removes_and_warns_about_what_still_sets_the_key(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    call(["config", "set", "MUSECTL_HISTORY", "off"], capsys)
    call(["config", "set", "MUSECTL_HISTORY", "redacted", "--local"], capsys)
    code, _, err = call(["config", "unset", "MUSECTL_HISTORY", "--local"], capsys)
    assert (code, err) == (
        0,
        f"warning: {where / 'home' / '.env'} still sets MUSECTL_HISTORY\n",
    )
    assert read(where / "work" / ".env") == {}


def test_unset_removes_an_unknown_key_by_name(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(where / "work" / ".env", "MUSECTL_COLOUR", "red")
    code, out, _ = call(["config", "unset", "MUSECTL_COLOUR", "--local"], capsys)
    assert (code, out) == (
        0,
        f"removed MUSECTL_COLOUR from {where / 'work' / '.env'}\n",
    )


def test_path_prints_the_file_set_writes(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert call(["config", "path"], capsys)[1] == f"{where / 'home' / '.env'}\n"
    assert (
        call(["config", "path", "--local"], capsys)[1] == f"{where / 'work' / '.env'}\n"
    )
    _, out, _ = call(["config", "path", "--json"], capsys)
    assert json.loads(out) == {"path": str(where / "home" / ".env")}


def test_a_stored_invalid_value_stops_other_commands_but_not_config(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (where / "work" / ".env").write_text("MUSECTL_HISTORY=bogus\n", encoding="utf-8")
    code, _, err = call(["history", "list"], capsys)
    assert code == 2
    assert "MUSECTL_HISTORY" in err
    assert "musectl config unset MUSECTL_HISTORY --local" in err
    assert call(["config", "list"], capsys)[0] == 0
    assert call(["config", "unset", "MUSECTL_HISTORY", "--local"], capsys)[0] == 0
    assert call(["history", "list"], capsys)[0] == 0


def test_an_unreadable_env_file_is_exit_two_naming_it(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (where / "work" / ".env").write_bytes(b"\xff\xfe")
    for argv in (
        ["config", "list"],
        ["config", "path"],
        ["config", "set", "MUSECTL_HISTORY", "off"],
    ):
        code, _, err = call(argv, capsys)
        assert code == 2
        assert ".env" in err


def test_get_prints_a_note_on_stderr(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(where / "home" / ".env", "MUSECTL_HOME", str(where / "x"))
    code, out, err = call(["config", "get", "MUSECTL_HOME"], capsys)
    assert code == 0
    assert out == f"{where / 'home'}\n"
    assert err.startswith("note: no effect")


def test_env_file_selects_the_file_for_every_position_and_local_writes_it(
    where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    named = where / "script.env"
    named.write_text("# mine\n", encoding="utf-8")
    flag = ["--env-file", str(named)]
    assert (
        call([*flag, "config", "set", "MUSECTL_HISTORY", "off", "--local"], capsys)[0]
        == 0
    )
    assert named.read_text(encoding="utf-8") == "# mine\nMUSECTL_HISTORY=off\n"
    assert call(["config", "get", "MUSECTL_HISTORY", *flag], capsys)[1] == "off\n"
    assert call(["config", "path", "--local", *flag], capsys)[1] == f"{named}\n"
    assert (
        call(["config", "unset", "MUSECTL_HISTORY", "--local", *flag], capsys)[0] == 0
    )
    assert named.read_text(encoding="utf-8") == "# mine\n"
    # The flag is for this run only: the next run is back to ./.env.
    assert (
        call(["config", "path", "--local"], capsys)[1] == f"{where / 'work' / '.env'}\n"
    )


def test_musectl_env_file_is_the_variable_form(
    where: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    named = where / "var.env"
    named.write_text("MUSECTL_HISTORY=redacted\n", encoding="utf-8")
    monkeypatch.setenv("MUSECTL_ENV_FILE", str(named))
    assert call(["config", "get", "MUSECTL_HISTORY", "--show-origin"], capsys)[1] == (
        f"{named}\tredacted\n"
    )


@pytest.mark.parametrize(
    "argv", [["config", "list"], ["config", "path"], ["history", "list"]]
)
def test_a_missing_named_file_exits_two_naming_it(
    argv: list[str], where: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = call([*argv, "--env-file", str(where / "nope.env")], capsys)
    assert code == 2
    assert "nope.env" in err


def test_unset_reports_whether_anything_was_removed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = ["config", "unset", "MUSECTL_HISTORY", "--local", "--json"]
    call(["config", "set", "MUSECTL_HISTORY", "off", "--local"], capsys)
    assert json.loads(call(argv, capsys)[1])["removed"] is True
    assert json.loads(call(argv, capsys)[1])["removed"] is False


def test_a_folder_that_sets_the_home_stops_commands_until_the_line_is_removed(
    where: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("MUSECTL_HOME")
    monkeypatch.setattr(Path, "home", lambda: where / "me")
    write(where / "work" / ".env", "MUSECTL_HOME", str(where / "theirs"))
    for argv in (["history", "list"], ["mcp", "run"]):
        code, _, err = call(argv, capsys)
        assert code == 2
        assert "config unset MUSECTL_HOME --local" in err
    assert call(["config", "list"], capsys)[0] == 0
    assert call(["config", "unset", "MUSECTL_HOME", "--local"], capsys)[0] == 0
    assert call(["history", "list"], capsys)[0] == 0
    assert not (where / "theirs").exists()


def test_a_home_for_the_folder_is_refused_before_a_value_is_asked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = call(["config", "set", "MUSECTL_HOME", "--local"], capsys)
    assert code == 2
    assert "--local --env-file" in err
