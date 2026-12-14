import json
import os
import stat
from pathlib import Path

import pytest

from musectl.adapters.config_file import config_path, load, resolve, save
from musectl.domain.problem import MuseProblem


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    for name in ("MUSECTL_CONFIG", "MUSECTL_TRANSPORT", "MUSECTL_HISTORY"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path / "home"


def test_the_path_is_in_the_home_unless_musectl_config_says_otherwise(
    home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert config_path() == home / "config.json"
    monkeypatch.setenv("MUSECTL_CONFIG", str(tmp_path / "mine.json"))
    assert config_path() == tmp_path / "mine.json"


def test_a_missing_file_is_no_settings() -> None:
    assert load() == {}
    assert resolve("transport") is None


def test_save_then_load_round_trips_and_keeps_the_file_private(home: Path) -> None:
    save({"transport": "noise"})
    assert load() == {"transport": "noise"}
    assert not list(home.glob("*.tmp"))
    if os.name == "posix":
        assert stat.S_IMODE(config_path().stat().st_mode) == 0o600


def test_the_environment_beats_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    save({"history": "off"})
    assert resolve("history") == "off"
    monkeypatch.setenv("MUSECTL_HISTORY", "redacted")
    assert resolve("history") == "redacted"
    monkeypatch.setenv("MUSECTL_HISTORY", "")
    assert resolve("history") == "off"


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "[]",
        '{"colour": "red"}',
        '{"transport": "carrier"}',
        '{"history": 3}',
    ],
)
def test_a_corrupt_file_is_refused_naming_the_file(content: str) -> None:
    path = config_path()
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    with pytest.raises(MuseProblem) as raised:
        load()
    assert raised.value.problem.exit_code == 2
    assert str(path) in raised.value.problem.detail


def test_an_unreadable_file_is_refused(home: Path) -> None:
    config_path().mkdir(parents=True)  # a directory where the file should be
    with pytest.raises(MuseProblem, match="config.json"):
        load()


def test_save_writes_sorted_json() -> None:
    save({"transport": "browser", "history": "off"})
    assert json.loads(config_path().read_text(encoding="utf-8")) == {
        "history": "off",
        "transport": "browser",
    }


def test_a_failed_save_leaves_no_temporary_file(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        save({"transport": "noise"})
    assert not list(home.glob("*.tmp"))
