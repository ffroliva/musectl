import os
from pathlib import Path

import pytest

from musectl.adapters.profiles import list_profiles, migrate_single_account, profile_dir
from musectl.domain.problem import MuseProblem


def test_a_profile_lives_in_its_own_folder_of_the_home(tmp_path: Path) -> None:
    assert profile_dir(tmp_path, "denon82") == tmp_path / "profile_denon82"


def test_profiles_are_the_profile_folders_with_valid_names(tmp_path: Path) -> None:
    for name in (
        "profile_work",
        "profile_denon82",
        "profile_bad name",
        "profile",
        "profile-abcd1234",
    ):
        (tmp_path / name).mkdir()
    (tmp_path / "profile_file").write_text("x")
    assert list_profiles(tmp_path) == ["denon82", "work"]


def test_no_home_has_no_profiles(tmp_path: Path) -> None:
    assert list_profiles(tmp_path / "missing") == []


def _single_account_home(home: Path) -> None:
    for name in (
        "session.json",
        "cache.db",
        "cache.db-wal",
        "history.db",
        "voices.json",
        ".env",
    ):
        (home / name).write_text(name)


def test_a_single_account_home_becomes_the_default_profile(tmp_path: Path) -> None:
    _single_account_home(tmp_path)
    assert migrate_single_account(tmp_path) is True
    target = tmp_path / "profile_default"
    for name in ("session.json", "cache.db", "cache.db-wal", "history.db"):
        assert (target / name).read_text() == name
        assert not (tmp_path / name).exists()
    for shared in ("voices.json", ".env"):  # these stay shared by every profile
        assert (tmp_path / shared).exists()
    assert list_profiles(tmp_path) == ["default"]


def test_moving_twice_changes_nothing(tmp_path: Path) -> None:
    _single_account_home(tmp_path)
    migrate_single_account(tmp_path)
    assert migrate_single_account(tmp_path) is False
    assert (tmp_path / "profile_default" / "session.json").exists()


def test_a_home_with_profiles_is_not_moved(tmp_path: Path) -> None:
    (tmp_path / "session.json").write_text("old")
    (tmp_path / "profile_work").mkdir()
    assert migrate_single_account(tmp_path) is False
    assert (tmp_path / "session.json").exists()


def test_a_signed_out_home_keeps_its_history_in_the_default_profile(
    tmp_path: Path,
) -> None:
    (tmp_path / "history.db").write_text("h")
    assert migrate_single_account(tmp_path) is True
    assert (tmp_path / "profile_default" / "history.db").read_text() == "h"


def test_an_empty_home_makes_no_profile(tmp_path: Path) -> None:
    (tmp_path / "voices.json").write_text("v")
    assert migrate_single_account(tmp_path) is False
    assert list_profiles(tmp_path) == []


def test_a_file_the_profile_already_has_stays_in_the_home(tmp_path: Path) -> None:
    (tmp_path / "profile_default").mkdir()
    (tmp_path / "profile_default" / "history.db").write_text("new")
    (tmp_path / "history.db").write_text("old")
    assert migrate_single_account(tmp_path) is False
    assert (tmp_path / "history.db").read_text() == "old"


def test_a_file_that_cannot_move_keeps_the_session_where_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _single_account_home(tmp_path)
    real = os.replace

    def busy(src: str | Path, dst: str | Path) -> None:
        if Path(src).name == "history.db":
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(os, "replace", busy)
    with pytest.raises(MuseProblem) as exc:
        migrate_single_account(tmp_path)
    assert "close" in exc.value.problem.detail
    assert (tmp_path / "session.json").exists()  # moved last, so a retry starts again
    monkeypatch.setattr(os, "replace", real)
    assert migrate_single_account(tmp_path) is True
    assert (tmp_path / "profile_default" / "history.db").read_text() == "history.db"
    assert (tmp_path / "profile_default" / "cache.db").read_text() == "cache.db"
