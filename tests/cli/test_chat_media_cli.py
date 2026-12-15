from __future__ import annotations

import json
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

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
    }
    assert body["media"][0]["message_id"] == "m1"
    assert ("transcript", None, 500) in chat.calls
    assert library.reads == 0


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
