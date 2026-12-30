"""Unit tests for the opt-in live-test guard; no live tests are run here."""

from __future__ import annotations

import os
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import pytest

from musectl import configurator
from musectl.adapters.profiles import profile_dir
from tests.conftest import _isolated_home
from tests.e2e.conftest import require_live_opt_in
from tests.e2e.live_guard import live_skip_reason
from tests.e2e.test_coverage_gate import covered_commands, missing_live_commands
from tests.e2e.test_live_commands import (
    isolated_session_home,
    login_state,
)
from tests.e2e.test_live_commands import test_auth_login as login_case


def test_live_guard_requires_explicit_opt_in() -> None:
    assert live_skip_reason("docs", "", True) == (
        "set MUSECTL_LIVE=1 to run live tests"
    )
    assert live_skip_reason("docs", "true", True) == (
        "set MUSECTL_LIVE=1 to run live tests"
    )


def test_auth_login_requires_a_person_at_a_terminal() -> None:
    assert live_skip_reason("auth login", "1", False) == (
        "auth login requires -s and an interactive terminal"
    )


def test_opted_in_noninteractive_live_test_can_run() -> None:
    assert live_skip_reason("docs", "1", False) is None
    assert live_skip_reason("auth login", "1", True) is None


def test_live_test_keeps_the_shared_session_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shared_home = tmp_path / "session-home"
    monkeypatch.setenv("MUSECTL_HOME", str(shared_home))
    request = SimpleNamespace(
        node=SimpleNamespace(get_closest_marker=lambda name: object())
    )
    cast(Any, _isolated_home).__wrapped__(tmp_path, monkeypatch, request)
    assert Path(os.environ["MUSECTL_HOME"]) == shared_home


def test_live_session_home_is_removed_after_fixture_teardown(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MUSECTL_HOME", raising=False)
    fixture = cast(Any, isolated_session_home).__wrapped__(tmp_path_factory)
    next(fixture)
    live_home = Path(os.environ["MUSECTL_HOME"])
    (live_home / "session.json").write_text("fixture only", encoding="utf-8")
    with pytest.raises(StopIteration):
        next(fixture)
    assert not live_home.exists()


@pytest.mark.parametrize("profile", [None, "paper-kite"])
def test_a_reused_session_is_a_copy_and_needs_no_login(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    profile: str | None,
) -> None:
    own = tmp_path / "own"
    monkeypatch.setenv("MUSECTL_HOME", str(own))
    if profile:
        monkeypatch.setenv("MUSECTL_PROFILE", profile)
        profile_dir(own, "other").mkdir(parents=True)
    session = profile_dir(own, profile or "default") / "session.json"
    session.parent.mkdir(parents=True)
    session.write_bytes(b"fixture only")
    monkeypatch.setenv("MUSECTL_LIVE_REUSE_SESSION", "1")
    fixture = cast(Any, isolated_session_home).__wrapped__(tmp_path_factory)
    next(fixture)
    live_home = Path(os.environ["MUSECTL_HOME"])
    assert live_home != own
    assert cast(Any, login_state).__wrapped__(None) == {"logged_in": True}
    copied = configurator.profile_home() / "session.json"
    assert copied == live_home / session.relative_to(own)
    assert copied.read_bytes() == b"fixture only"
    copied.unlink()
    with pytest.raises(StopIteration):
        next(fixture)
    assert Path(os.environ["MUSECTL_HOME"]) == own
    assert not live_home.exists()
    assert session.read_bytes() == b"fixture only"
    unused = cast(Any, None)
    with pytest.raises(pytest.skip.Exception, match="reuses a saved session"):
        login_case(unused, {"logged_in": True})


def test_failed_session_copy_restores_home_and_removes_temporary_files(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    own = tmp_path / "own"
    monkeypatch.setenv("MUSECTL_HOME", str(own))
    monkeypatch.setenv("MUSECTL_LIVE_REUSE_SESSION", "1")
    session = configurator.profile_home() / "session.json"
    session.parent.mkdir(parents=True)
    session.write_bytes(b"fixture only")
    live_home = tmp_path / "isolated"
    live_home.mkdir()
    monkeypatch.setattr(tmp_path_factory, "mktemp", lambda name: live_home)

    def fail_copy(source, destination):
        raise OSError("copy failed")

    monkeypatch.setattr("shutil.copy2", fail_copy)
    fixture = cast(Any, isolated_session_home).__wrapped__(tmp_path_factory)
    with pytest.raises(OSError, match="copy failed"):
        next(fixture)
    assert Path(os.environ["MUSECTL_HOME"]) == own
    assert not live_home.exists()
    assert session.read_bytes() == b"fixture only"


def test_reusing_a_session_that_does_not_exist_fails(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "empty"))
    monkeypatch.setenv("MUSECTL_LIVE_REUSE_SESSION", "1")
    fixture = cast(Any, isolated_session_home).__wrapped__(tmp_path_factory)
    with pytest.raises(pytest.fail.Exception, match="no saved session"):
        next(fixture)
    assert os.environ["MUSECTL_HOME"] == str(tmp_path / "empty")


def test_opted_in_login_without_terminal_fails_with_run_instructions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MUSECTL_LIVE", "1")

    def login_test() -> None:
        pass

    login_test.__e2e_commands__ = ("auth login",)  # type: ignore[attr-defined]
    login_test.pytestmark = [pytest.mark.e2e]  # type: ignore[attr-defined]
    request = SimpleNamespace(
        node=SimpleNamespace(get_closest_marker=lambda name: pytest.mark.e2e),
        function=login_test,
    )
    guard = cast(Any, require_live_opt_in).__wrapped__
    with pytest.raises(pytest.fail.Exception, match="requires -s"):
        guard(request)


def test_live_coverage_gate_reports_a_removed_case() -> None:
    def test_one() -> None:
        pass

    test_one.__e2e_commands__ = ("docs",)  # type: ignore[attr-defined]
    test_one.pytestmark = [pytest.mark.e2e]  # type: ignore[attr-defined]
    cases = ModuleType("cases")
    cases.__dict__["test_one"] = test_one
    assert missing_live_commands({"docs", "credits"}, cases) == {"credits"}


def test_live_coverage_ignores_generation_rejection_cases() -> None:
    def test_image_rejects_missing_reference() -> None:
        pass

    test_image_rejects_missing_reference.__e2e_commands__ = ("image i2i",)  # type: ignore[attr-defined]
    test_image_rejects_missing_reference.pytestmark = [pytest.mark.e2e]  # type: ignore[attr-defined]
    cases = ModuleType("cases")
    cases.__dict__[test_image_rejects_missing_reference.__name__] = (
        test_image_rejects_missing_reference
    )
    assert covered_commands(cases) == set()
    assert missing_live_commands({"image i2i"}, cases) == {"image i2i"}


def test_live_collection_orders_auth_around_commands() -> None:
    from tests.e2e import conftest

    items = [
        SimpleNamespace(name=name)
        for name in (
            "test_auth_logout",
            "test_search_live",
            "test_auth_login",
            "test_files_ls_live",
        )
    ]
    hook = getattr(conftest, "pytest_collection_modifyitems", lambda items: None)
    hook(items)
    assert [item.name for item in items] == [
        "test_auth_login",
        "test_search_live",
        "test_files_ls_live",
        "test_auth_logout",
    ]


@pytest.mark.parametrize(
    "name",
    [
        "test_library_list_live",
        "test_files_ls_live",
        "test_files_get_live",
        "test_library_get_live",
        "test_feed_sync",
        "test_credits",
        "test_settings_show",
        "test_noise_ping_live",
        "test_chat_list_live",
        "test_main_chat_read_by_its_id_is_cached_once_live",
        "test_voice_list_live",
        "test_chat_media_live",
        "test_chat_show_live",
        "test_search_live",
        "test_chat_sync_all_live",
        "test_mcp_run_live_read_tools",
    ],
)
def test_session_cases_require_successful_login(name: str) -> None:
    from tests.e2e import test_live_commands as live

    marks = getattr(getattr(live, name), "pytestmark", [])
    assert any(
        mark.name == "usefixtures" and "signed_in" in mark.args for mark in marks
    )


def test_signed_in_guard_skips_without_successful_login() -> None:
    from tests.e2e import test_live_commands as live

    guard = getattr(live, "signed_in", None)
    assert guard is not None
    signed_in = cast(Any, guard).__wrapped__
    with pytest.raises(pytest.skip.Exception, match="successful auth login"):
        signed_in({"logged_in": False})
