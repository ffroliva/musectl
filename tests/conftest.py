"""Shared fakes. No test reaches muse.ai or the real session home."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime

import pytest

from musectl.cli import Deps
from musectl.domain.media import Turn
from musectl.domain.problem import MuseProblem
from musectl.domain.usage import Usage
from tests.memory_history import MemoryHistory

USAGE = Usage(
    plan="Muse Free",
    percent_used=1,
    resets_at=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
    quota_status="SUFFICIENT",
    topup_label="0% used (1B tokens left)",
    topup_balance=5_000_000,
    topup_total=5_000_000,
)


class FakeGateway:
    """A ``MuseGateway`` that records calls and answers from its attributes."""

    def __init__(self) -> None:
        self.turns: list[Turn] = []
        self.logins: list[float] = []
        self.logged_in = True
        self.media = b"ID3fake-mp3"
        self.error: BaseException | MuseProblem | None = None

    def _raise(self) -> None:
        if self.error is not None:
            raise self.error

    async def login(self, timeout_s: float) -> tuple[list[str], list[str]]:
        self._raise()
        self.logins.append(timeout_s)
        self.logged_in = True
        return [".muse.ai"], ["facebook.com"]

    async def logout(self) -> bool:
        self._raise()
        was, self.logged_in = self.logged_in, False
        return was

    async def check_session(self) -> bool:
        self._raise()
        return self.logged_in

    async def read_usage(self) -> Usage:
        self._raise()
        return USAGE

    async def generate(self, turn: Turn) -> bytes:
        self.turns.append(turn)
        self._raise()
        return self.media


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path_factory, monkeypatch, request):
    if request.node.get_closest_marker("e2e") is not None:
        return
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path_factory.mktemp("musectl") / "home"))


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def deps(gateway: FakeGateway) -> Deps:
    return Deps(gateway, nullcontext, MemoryHistory())
