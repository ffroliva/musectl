"""Shared fakes. No test reaches muse.ai or the real session home."""

from __future__ import annotations

import os
import time
from contextlib import nullcontext
from datetime import UTC, datetime

import pytest

from musectl.cli import Deps
from musectl.domain.account_settings import (
    AccountSettings,
    SettingChange,
    parse_account_settings,
)
from musectl.domain.chat_send import ChatPrompt, ChatReply
from musectl.domain.conversation import ConversationId
from musectl.domain.media import Generated, Turn
from musectl.domain.problem import MuseProblem
from musectl.domain.usage import Usage
from tests.memory_history import MemoryHistory

# `git rebase --exec` and git hooks export these; a test's `git -C <tmp>` would then act on
# the real repository (it rewrote its config and origin/develop once).
REPOSITORY_VARIABLES = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)


BUDGET_SECONDS = 180  # the longest a whole run may take
_STARTED = pytest.StashKey[float]()


def budget_warning(seconds: float) -> str | None:
    if seconds <= BUDGET_SECONDS:
        return None
    return (
        f"the run took {seconds:.0f} s, over the {BUDGET_SECONDS} s budget: "
        "optimize the tests before continuing (docs/TESTING.md)"
    )


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    if warning := budget_warning(time.monotonic() - config.stash[_STARTED]):
        terminalreporter.write_line(warning, yellow=True, bold=True)


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """CI runs a slow shard in slices: ``PYTEST_SLICE=1/2`` keeps the first of two.

    The slices split the tests by measured time (``scripts/ci/shard_times.py``).
    Only under ``CI``, so that a variable left in a shell never skips tests locally.
    """
    # Popped, so that a pytest run started by a test is not sliced again.
    chosen = os.environ.pop("PYTEST_SLICE", "")
    if chosen and os.environ.get("CI"):
        # Imported here: the source distribution ships tests/ without scripts/.
        from scripts.ci.shard_times import load_durations, slice_owners

        part, parts = map(int, chosen.split("/"))
        tests = [item.nodeid for item in items]
        owners = slice_owners(tests, parts, load_durations())
        items[:] = [
            item for item, owner in zip(items, owners, strict=True) if owner == part - 1
        ]
    if config.getoption("--sharpit", False):
        # Each command opens the local file and reads its version again, so a test that runs
        # five commands would count as a repeated query, one accepted finding per test.
        reason = "the database is a local file that each command opens again"
        accepted = pytest.mark.sharpit(allow_n_plus_one=True, reason=reason)
        for item in items:
            item.add_marker(accepted)


def pytest_configure(config: pytest.Config) -> None:
    config.stash[_STARTED] = time.monotonic()
    for name in REPOSITORY_VARIABLES:
        os.environ.pop(name, None)


USAGE = Usage(
    plan="Muse Free",
    percent_used=1,
    resets_at=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
    quota_status="SUFFICIENT",
    topup_label="0% used (1B tokens left)",
    topup_balance=5_000_000,
    topup_total=5_000_000,
)


SAMPLE_MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x00\xff\xe3\x14\xc0" + bytes(44)
SAMPLE_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x10\x00\x00\x00\x09"
    + bytes(9)
    + b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class FakeGateway:
    """A ``MuseGateway`` that records calls and answers from its attributes."""

    def __init__(self) -> None:
        self.turns: list[Turn] = []
        self.messages: list[ChatPrompt] = []
        self.logins: list[float] = []
        self.logged_in = True
        self.media = SAMPLE_MP3
        self.reply = ChatReply("Reply from Muse.")
        self.chat: ConversationId | None = None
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

    async def read_account_settings(self) -> AccountSettings:
        self._raise()
        return parse_account_settings({"General": {"checked": ["Blue"]}})

    async def change_account_setting(self, change: SettingChange) -> str | bool:
        self._raise()
        return "Blue"

    async def generate(self, turn: Turn) -> Generated:
        self.turns.append(turn)
        self._raise()
        return Generated(self.media, self.chat)

    async def send_message(self, prompt: ChatPrompt) -> ChatReply:
        self.messages.append(prompt)
        self._raise()
        return self.reply


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path_factory, monkeypatch, request):
    if request.node.get_closest_marker("e2e") is not None:
        return
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path_factory.mktemp("musectl") / "home"))
    for name in ("MUSECTL_PROFILE", "MUSECTL_MAX_GENERATIONS", "MUSECTL_NO_SPEND"):
        monkeypatch.delenv(name, raising=False)
    from musectl import configurator
    from musectl.adapters import dotenv_file

    configurator.use_profile(None)
    dotenv_file.use(None)  # --env-file of an earlier test


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def deps(gateway: FakeGateway) -> Deps:
    return Deps(gateway, nullcontext, MemoryHistory())


class Locks:
    """The generation lock, counting how often it is taken."""

    def __init__(self) -> None:
        self.taken = 0

    def __call__(self) -> nullcontext[None]:
        self.taken += 1
        return nullcontext()


@pytest.fixture
def locks() -> Locks:
    return Locks()


@pytest.fixture
def usage_reads(gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The usage reads the browser was asked for: a failure raised there is swallowed."""
    reads: list[str] = []

    async def read_usage() -> Usage:
        reads.append("read")
        return USAGE

    monkeypatch.setattr(gateway, "read_usage", read_usage)
    return reads
