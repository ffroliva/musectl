from __future__ import annotations

import json
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from musectl.adapters.output import FolderOutput
from musectl.application.ports import LibraryPort
from musectl.cli import Deps, run
from musectl.domain.conversation import MediaLink, Message, MessageRole
from tests.conftest import FakeGateway
from tests.fake_conversations import FakeConversations
from tests.memory_history import MemoryHistory


class Library:
    def __init__(self) -> None:
        self.reads = 0

    @asynccontextmanager
    async def session(self):
        yield self

    async def read_bytes(self, ref, max_bytes):
        self.reads += 1
        return b"media"


def _deps(tmp_path: Path):
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    chat = FakeConversations(
        messages=(
            Message(
                "m1",
                MessageRole.ASSISTANT,
                "",
                (MediaLink("image", "workspace/a.png"),),
                stamp,
            ),
        )
    )
    library = Library()
    deps = Deps(
        FakeGateway(),
        nullcontext,
        MemoryHistory(),
        conversations=chat,
        library=cast(LibraryPort, library),
        folder=lambda path, overwrite: FolderOutput(path, overwrite),
    )
    return deps, chat, library


def test_media_json_has_frozen_keys_and_lists_without_reading(tmp_path, capsys) -> None:
    deps, chat, library = _deps(tmp_path)
    assert run(["chat", "media", "--list", "--json"], deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert set(body) == {
        "media",
        "saved",
        "skipped",
        "conflicts",
        "failed",
        "unknown",
        "truncated",
        "stopped",
        "remaining",
    }
    assert body["media"][0]["message_id"] == "m1"
    assert ("transcript", None, 500) in chat.calls
    assert library.reads == 0


@pytest.mark.parametrize(
    ("since", "listed"),
    [("2026-12-01", 1), ("2026-12-02", 0), ("2026-12-01T00:00:00+00:00", 1)],
)
def test_since_accepts_a_plain_date_as_midnight_utc(tmp_path, capsys, since, listed):
    deps, _, _ = _deps(tmp_path)  # the one message is at 2026-12-01 00:00 UTC
    assert run(["chat", "media", "--list", "--since", since, "--json"], deps) == 0
    assert len(json.loads(capsys.readouterr().out)["media"]) == listed


def test_since_without_a_timezone_on_a_time_is_refused(tmp_path, capsys):
    deps, chat, _ = _deps(tmp_path)
    assert run(["chat", "media", "--list", "--since", "2026-12-01T10:00"], deps) == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err
    assert chat.calls == []


# date.fromisoformat reads the first eight characters of these and drops the rest.
@pytest.mark.parametrize("since", ["20261201T9", "2026120110", "20261201+1"])
def test_since_with_a_compact_date_and_more_is_refused(tmp_path, since):
    deps, chat, _ = _deps(tmp_path)
    assert run(["chat", "media", "--list", "--since", since], deps) == 2
    assert chat.calls == []


def test_media_json_download_collects_per_item_failure_and_continues(tmp_path, capsys):
    from musectl.domain.problem import not_found

    class FailingLibrary(Library):
        async def read_bytes(self, ref, max_bytes):
            self.reads += 1
            if ref.path.name == "b.png":
                raise not_found("missing")
            return b"media"

    deps, chat, _ = _deps(tmp_path)
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    chat.messages = (
        Message(
            "m1",
            MessageRole.ASSISTANT,
            "",
            tuple(MediaLink("image", f"workspace/{name}.png") for name in "abcde"),
            stamp,
        ),
    )
    failing = FailingLibrary()
    from dataclasses import replace

    deps = replace(deps, library=cast(LibraryPort, failing))
    assert run(["chat", "media", "--json", "-o", str(tmp_path)], deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert len(body["saved"]) == 4
    assert body["failed"] == [
        {
            "name": "b-14466f4f.png",
            "type": "https://github.com/ffroliva/musectl/blob/main/docs/problems.md#not-found",
        }
    ]


def test_bad_output_path_is_refused_before_transcript_connection(tmp_path):
    deps, chat, _ = _deps(tmp_path)
    bad = tmp_path / "file"
    bad.write_text("x")
    result = run(["chat", "media", "-o", str(bad)], deps)
    assert result == 2
    assert chat.calls == []


def test_media_download_uses_one_library_session(tmp_path, capsys):
    deps, _, library = _deps(tmp_path)
    sessions = 0
    original = library.session

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def counted_session():
        nonlocal sessions
        sessions += 1
        async with original():
            yield library

    library.session = counted_session
    assert run(["chat", "media", "-o", str(tmp_path)], deps) == 0
    assert sessions == 1
    assert "1 saved, 0 skipped" in capsys.readouterr().out


def test_session_expiry_stops_remaining_media_and_returns_problem_code(
    tmp_path, capsys
):
    from dataclasses import replace

    from musectl.domain.problem import not_logged_in

    class ExpiringLibrary(Library):
        async def read_bytes(self, ref, max_bytes):
            self.reads += 1
            if self.reads == 2:
                raise not_logged_in("session expired")
            return b"media"

    deps, chat, _ = _deps(tmp_path)
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    chat.messages = (
        Message(
            "m1",
            MessageRole.ASSISTANT,
            "",
            tuple(MediaLink("image", f"workspace/{name}.png") for name in "abcd"),
            stamp,
        ),
    )
    library = ExpiringLibrary()
    deps = replace(deps, library=cast(LibraryPort, library))
    assert run(["chat", "media", "-o", str(tmp_path)], deps) == 3
    assert library.reads == 2
    assert len(list(tmp_path.glob("*.png"))) == 1
    assert "not logged in" in capsys.readouterr().err.lower()


def test_network_request_failure_marks_one_file_failed_and_continues(tmp_path, capsys):
    from dataclasses import replace

    from musectl.domain.problem import RequestFailed, network

    class OneFileFails(Library):
        async def read_bytes(self, ref, max_bytes):
            self.reads += 1
            if ref.path.name == "b.png":
                raise RequestFailed(network("one file returned HTTP 500").problem)
            return b"media"

    deps, chat, _ = _deps(tmp_path)
    chat.messages = (
        Message(
            "m1",
            MessageRole.ASSISTANT,
            "",
            tuple(MediaLink("image", f"workspace/{name}.png") for name in "abcde"),
            datetime(2026, 12, 1, tzinfo=UTC),
        ),
    )
    library = OneFileFails()
    deps = replace(deps, library=cast(LibraryPort, library))

    assert run(["chat", "media", "--json", "-o", str(tmp_path)], deps) == 0
    body = json.loads(capsys.readouterr().out)
    assert len(body["saved"]) == 4
    assert len(body["failed"]) == 1
    assert library.reads == 5


def test_three_consecutive_network_request_failures_stop_the_run(tmp_path):
    from dataclasses import replace

    from musectl.domain.problem import RequestFailed, network

    class FailingLibrary(Library):
        async def read_bytes(self, ref, max_bytes):
            self.reads += 1
            raise RequestFailed(network("request failed").problem)

    deps, chat, _ = _deps(tmp_path)
    chat.messages = (
        Message(
            "m1",
            MessageRole.ASSISTANT,
            "",
            tuple(MediaLink("image", f"workspace/{name}.png") for name in "abcde"),
            datetime(2026, 12, 1, tzinfo=UTC),
        ),
    )
    library = FailingLibrary()
    deps = replace(deps, library=cast(LibraryPort, library))

    assert run(["chat", "media", "-o", str(tmp_path)], deps) == 42
    assert library.reads == 3


def test_write_failure_stops_before_reading_the_next_file(tmp_path):
    from dataclasses import replace

    from musectl.domain.problem import capture_failed

    class FailingOutput(FolderOutput):
        def write_named(self, name, data):
            raise capture_failed("disk is full")

    deps, chat, library = _deps(tmp_path)
    chat.messages = (
        Message(
            "m1",
            MessageRole.ASSISTANT,
            "",
            tuple(MediaLink("image", f"workspace/{name}.png") for name in "ab"),
            datetime(2026, 12, 1, tzinfo=UTC),
        ),
    )
    deps = replace(deps, folder=lambda path, overwrite: FailingOutput(path, overwrite))

    assert run(["chat", "media", "-o", str(tmp_path)], deps) == 43
    assert library.reads == 1


def test_missing_media_link_is_failed_without_a_library_request(tmp_path, capsys):
    from dataclasses import replace

    deps, chat, library = _deps(tmp_path)
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    chat.messages = (
        Message(
            "m1",
            MessageRole.ASSISTANT,
            "",
            (MediaLink("image", "workspace/missing.png", True),),
            stamp,
        ),
    )
    assert (
        run(
            ["chat", "media", "--json", "-o", str(tmp_path)],
            replace(deps, library=cast(LibraryPort, library)),
        )
        == 0
    )
    body = json.loads(capsys.readouterr().out)
    assert body["failed"][0]["type"].endswith("#not-found")
    assert library.reads == 0


def test_sync_then_cached_media_list_keeps_question_mark_in_source(tmp_path, capsys):
    from dataclasses import replace

    from musectl.adapters.sqlite import CacheStore
    from tests.fake_conversations import ACCOUNT

    deps, chat, _ = _deps(tmp_path)
    chat.messages = (
        Message(
            "m1",
            MessageRole.ASSISTANT,
            "",
            (MediaLink("image", "workspace/What?.png"),),
            datetime(2026, 12, 1, tzinfo=UTC),
        ),
    )
    cache = CacheStore(tmp_path / "cache.db", "store")
    deps = replace(deps, cache=lambda: cache)

    assert run(["chat", "sync"], deps) == 0
    assert run(["chat", "media", "--cached", "--list", "--json"], deps) == 0
    body = json.loads(capsys.readouterr().out.splitlines()[-1])

    assert (
        cache.transcript(ACCOUNT, None, 10).messages[0].media[0].source
        == "workspace/What?.png"
    )
    assert body["media"][0]["name"] == "What?.png"


def test_media_list_escapes_terminal_controls_in_message_id(tmp_path, capsys):
    deps, chat, _ = _deps(tmp_path)
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    chat.messages = (
        Message(
            "\x1b]52;c;x\x07",
            MessageRole.ASSISTANT,
            "",
            (MediaLink("image", "workspace/a.png"),),
            stamp,
        ),
    )
    assert run(["chat", "media", "--list"], deps) == 0
    assert "\x1b" not in capsys.readouterr().out


def test_no_match_is_success_with_empty_list(tmp_path, capsys) -> None:
    deps, _, _ = _deps(tmp_path)
    assert run(["chat", "media", "--list", "--type", "audio", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["media"] == []


def test_bad_filter_is_refused_before_chat_connection(tmp_path) -> None:
    deps, chat, _ = _deps(tmp_path)
    assert run(["chat", "media", "--type", "bogus", "--list"], deps) == 2
    assert chat.calls == []


def test_cached_requires_list(tmp_path) -> None:
    deps, chat, _ = _deps(tmp_path)
    assert run(["chat", "media", "--cached"], deps) == 2
    assert chat.calls == []


def test_list_does_not_require_library_adapter(tmp_path, capsys) -> None:
    from dataclasses import replace

    deps, _, _ = _deps(tmp_path)
    assert run(["chat", "media", "--list", "--json"], replace(deps, library=None)) == 0
    assert json.loads(capsys.readouterr().out)["media"]


def test_media_json_reports_unknown_when_cached_and_truncation_when_live(
    tmp_path, capsys
) -> None:
    from dataclasses import replace

    from musectl.adapters.sqlite import CacheStore
    from musectl.domain.conversation import MediaLink, Message, MessageRole, Transcript
    from tests.fake_conversations import ACCOUNT, message

    deps, chat, _ = _deps(tmp_path)
    cache = CacheStore(tmp_path / "cache.db", "store")
    cached_message = message(
        "cached",
        1,
        media=(
            MediaLink("image", "https://cdn.example/a.png"),
            MediaLink("image", "workspace/b.png"),
        ),
    )
    cache.apply_transcript(ACCOUNT, Transcript(None, (cached_message,)))
    cache.remember_account_key(ACCOUNT)
    cache_deps = replace(deps, cache=lambda: cache)
    assert run(["chat", "media", "--cached", "--list", "--json"], cache_deps) == 0
    cached_body = json.loads(capsys.readouterr().out)
    assert cached_body["unknown"] is None
    assert [entry["name"] for entry in cached_body["media"]] == ["b.png"]
    assert (
        run(
            ["chat", "media", "--cached", "--list", "--json"],
            replace(cache_deps, library=None),
        )
        == 0
    )
    capsys.readouterr()

    from dataclasses import replace as dc_replace

    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    chat.messages = tuple(
        Message(f"m{i}", MessageRole.ASSISTANT, "", (), stamp, unknown_media=3)
        for i in range(501)
    )
    chat.more = True
    assert (
        run(["chat", "media", "--list", "--json"], dc_replace(deps, library=None)) == 0
    )
    live_body = json.loads(capsys.readouterr().out)
    assert live_body["truncated"] is True
    assert live_body["unknown"] == 1500


@pytest.mark.parametrize("kind", [None, "audio", "image", "video"])
def test_recovery_list_commands_are_read_only_and_leave_consent_unchanged(
    tmp_path, kind
):
    import os

    from musectl.adapters import telemetry_upload
    from musectl.cli import build_parser

    home = Path(os.environ["MUSECTL_HOME"])
    assert telemetry_upload.consent_at(home) is None
    argv = ["--transport", "noise", "chat"]
    argv += ["media", "--list", "--type", kind] if kind else ["list"]
    parsed = build_parser().parse_args(argv)
    assert parsed.transport == "noise"
    assert parsed.command == "chat"
    deps, chat, library = _deps(tmp_path)
    out = tmp_path / "never-written"
    if kind:
        argv.extend(["-o", str(out)])
    assert run(argv, deps) == 0
    assert library.reads == 0
    assert not out.exists()
    assert len(chat.calls) == 1
    assert telemetry_upload.consent_at(home) is None
    assert not (home / telemetry_upload.CONSENT_FILE).exists()
