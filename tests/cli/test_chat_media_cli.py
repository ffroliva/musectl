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
    assert set(body) == {"media", "saved", "skipped", "conflicts", "unknown"}
    assert body["media"][0]["message_id"] == "m1"
    assert ("transcript", None, 500) in chat.calls
    assert library.reads == 0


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
