import json
import os
from pathlib import Path

import pytest

from musectl.adapters.config_file import config_path
from musectl.cli import run


def call(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = run(argv, lambda: pytest.fail("offline command requested deps"))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("MUSECTL_CONFIG", "MUSECTL_TRANSPORT", "MUSECTL_HISTORY"):
        monkeypatch.delenv(name, raising=False)


def test_set_get_unset_round_trip(capsys: pytest.CaptureFixture[str]) -> None:
    assert call(["config", "set", "transport", "noise"], capsys)[0] == 0
    code, out, _ = call(["config", "get", "transport", "--json"], capsys)
    assert (code, json.loads(out)) == (
        0,
        {"key": "transport", "value": "noise", "source": "config file"},
    )
    assert call(["config", "unset", "transport"], capsys)[0] == 0
    _, out, _ = call(["config", "get", "transport"], capsys)
    assert out.strip() == "auto"
    assert json.loads(config_path().read_text(encoding="utf-8")) == {}


def test_the_environment_shows_as_the_source(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    call(["config", "set", "history", "off"], capsys)
    monkeypatch.setenv("MUSECTL_HISTORY", "redacted")
    _, out, _ = call(["config", "get", "history", "--json"], capsys)
    assert json.loads(out) == {
        "key": "history",
        "value": "redacted",
        "source": "environment",
    }


def test_list_shows_every_key(capsys: pytest.CaptureFixture[str]) -> None:
    call(["config", "set", "history", "off"], capsys)
    _, out, _ = call(["config", "list", "--json"], capsys)
    rows = {r["key"]: r for r in json.loads(out)["settings"]}
    assert rows["history"]["value"] == "off"
    assert rows["transport"]["source"] == "default"
    assert rows["transport"]["allowed"] == ["auto", "noise", "browser"]
    _, text, _ = call(["config", "list"], capsys)
    assert "history = off (config file)" in text


@pytest.mark.parametrize(
    "argv",
    [
        ["config", "set", "colour", "red"],
        ["config", "set", "transport", "carrier"],
        ["config", "unset", "colour"],
        ["config", "get", "colour"],
    ],
)
def test_a_bad_key_or_value_exits_two_and_writes_nothing(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = call(argv, capsys)
    assert code == 2
    assert "transport" in err
    assert not config_path().exists()


def test_path_prints_the_file_in_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MUSECTL_CONFIG", str(tmp_path / "script.json"))
    _, out, _ = call(["config", "path", "--json"], capsys)
    assert json.loads(out) == {"path": str(tmp_path / "script.json")}
    call(["config", "set", "transport", "browser"], capsys)
    assert (tmp_path / "script.json").is_file()


def test_a_corrupt_file_is_exit_two_naming_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = config_path()
    path.parent.mkdir(parents=True)
    path.write_text("{oops", encoding="utf-8")
    for argv in (["config", "list"], ["config", "set", "history", "off"]):
        code, _, err = call(argv, capsys)
        assert code == 2
        assert os.fspath(path).replace("\\", "\\\\") in err


def test_unset_of_a_setting_that_was_never_stored_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = call(["config", "unset", "history", "--json"], capsys)
    assert (code, json.loads(out)) == (0, {"key": "history", "removed": False})
    assert not config_path().exists()
