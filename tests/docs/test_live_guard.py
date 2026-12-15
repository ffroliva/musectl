"""Unit tests for the opt-in live-test guard; no live tests are run here."""

from __future__ import annotations

import os
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import pytest

from tests.conftest import _isolated_home
from tests.e2e.conftest import require_live_opt_in
from tests.e2e.live_guard import live_skip_reason
from tests.e2e.test_coverage_gate import covered_commands, missing_live_commands
from tests.e2e.test_live_commands import isolated_session_home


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
