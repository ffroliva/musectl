import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from musectl.adapters.output import FolderOutput
from musectl.application.conversations import media_refs, save_chat_media
from musectl.application.ports import LibraryPort
from musectl.domain.conversation import MediaLink, Message, MessageRole, Transcript
from musectl.domain.media_filter import MediaFilter
from musectl.domain.problem import (
    MuseProblem,
    capture_failed,
    invalid_input,
    protocol_changed,
    rate_limited,
)
from tests.fake_conversations import FakeConversations


def _transcript() -> Transcript:
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    messages = tuple(
        Message(
            f"m{i}",
            MessageRole.ASSISTANT,
            "",
            (MediaLink(kind, f"workspace/a.{ext}"),),
            stamp.replace(second=i),
        )
        for i, (kind, ext) in enumerate(
            (("image", "png"), ("video", "mp4"), ("audio", "mp3"))
        )
    )
    return Transcript(None, messages)


def test_type_filter_selects_only_matching_media() -> None:
    result = media_refs(_transcript(), MediaFilter.parse(["video"], []), None)
    assert [link.kind for _, link, _ in result.items] == ["video"]


def test_extension_filter_is_case_insensitive() -> None:
    result = media_refs(_transcript(), MediaFilter.parse([], ["MP3"]), None)
    assert [ref.path.name for _, _, ref in result.items] == ["a.mp3"]


def test_since_keeps_newer_messages() -> None:
    since = datetime(2026, 12, 1, 0, 0, 1, 500_000, tzinfo=UTC)
    result = media_refs(_transcript(), MediaFilter.parse([], []), since)
    assert [message.id for message, _, _ in result.items] == ["m2"]


def test_legacy_url_source_counts_unknown_and_workspace_source_remains_listed() -> None:
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    transcript = Transcript(
        None,
        (
            Message(
                "m1",
                MessageRole.ASSISTANT,
                "",
                (
                    MediaLink("image", "https://cdn.example/a.png"),
                    MediaLink("image", "workspace/b.png"),
                ),
                stamp,
            ),
        ),
    )
    result = media_refs(transcript, MediaFilter.parse([], []), None)
    assert result.unknown == 1
    assert [ref.path.name for _, _, ref in result.items] == ["b.png"]


def test_invalid_workspace_path_counts_unknown_and_keeps_valid_media() -> None:
    stamp = datetime(2026, 12, 1, tzinfo=UTC)
    transcript = Transcript(
        None,
        (
            Message(
                "m1",
                MessageRole.ASSISTANT,
                "",
                (
                    MediaLink("image", "workspace/../x.png"),
                    MediaLink("image", "workspace/good.png"),
                ),
                stamp,
            ),
        ),
    )
    result = media_refs(transcript, MediaFilter.parse([], []), None)
    assert result.unknown == 1
    assert [ref.path.name for _, _, ref in result.items] == ["good.png"]


def test_same_basename_from_two_sources_is_saved_under_distinct_names(tmp_path) -> None:
    class Library:
        @asynccontextmanager
        async def session(self):
            yield self

        async def read_bytes(self, ref, max_bytes):
            return ref.path.text.encode()

    message = Message(
        "m1",
        MessageRole.ASSISTANT,
        "",
        (
            MediaLink("image", "workspace/a/out.png"),
            MediaLink("image", "workspace/b/out.png"),
        ),
        None,
    )
    report = asyncio.run(
        save_chat_media(
            FakeConversations(messages=(message,)),
            cast(LibraryPort, Library()),
            None,
            None,
            MediaFilter.parse([], []),
            None,
            FolderOutput(tmp_path, False),
            False,
            False,
        )
    )
    assert len(report.saved) == 2
    assert len({path.name for path in report.saved}) == 2


def test_existing_media_does_not_open_library_session(tmp_path) -> None:
    class Library:
        sessions = 0

        @asynccontextmanager
        async def session(self):
            self.sessions += 1
            yield self

        async def read_bytes(self, ref, max_bytes):
            return b"bytes"

    library = Library()
    out = FolderOutput(tmp_path, False)
    out.check()
    existing_name = out.name_for("a.png", "m0/workspace/a.png", "png")
    out.write_named(existing_name, b"bytes")
    asyncio.run(
        save_chat_media(
            FakeConversations(messages=_transcript().messages[:1]),
            cast(LibraryPort, library),
            None,
            None,
            MediaFilter.parse([], []),
            None,
            out,
            False,
            False,
        )
    )
    assert library.sessions == 1


class _Library:
    def __init__(self, fail_at: int | None = None, error=None) -> None:
        self.calls = 0
        self.fail_at = fail_at
        self.error = error or rate_limited("request budget exhausted")

    @asynccontextmanager
    async def session(self):
        yield self

    async def read_bytes(self, ref, max_bytes):
        self.calls += 1
        if self.calls == self.fail_at:
            raise self.error
        return b"bytes"


def test_rate_limit_mid_download_reports_the_items_not_tried(tmp_path: Path) -> None:
    library = _Library(fail_at=1)
    report = asyncio.run(
        save_chat_media(
            FakeConversations(messages=_transcript().messages),
            cast(LibraryPort, library),
            None,
            None,
            MediaFilter.parse([], []),
            None,
            FolderOutput(tmp_path, False),
            False,
            False,
        )
    )
    assert report.stopped is True
    assert report.failed == ()
    assert len(report.remaining) == 3
    assert library.calls == 1


@pytest.mark.parametrize(
    "error",
    [
        invalid_input("file exceeds the allowed download size"),
        capture_failed("size mismatch"),
    ],
)
def test_one_unreadable_item_does_not_stop_the_download(
    tmp_path: Path, error: MuseProblem
) -> None:
    library = _Library(fail_at=2, error=error)
    report = asyncio.run(
        save_chat_media(
            FakeConversations(messages=_transcript().messages),
            cast(LibraryPort, library),
            None,
            None,
            MediaFilter.parse([], []),
            None,
            FolderOutput(tmp_path, False),
            False,
            False,
        )
    )
    assert len(report.saved) == 2
    assert [item["type"] for item in report.failed] == [error.problem.type]
    assert report.stopped is False


def test_protocol_change_stops_the_download(tmp_path: Path) -> None:
    library = _Library(fail_at=2, error=protocol_changed("connection broken"))
    operation = save_chat_media(
        FakeConversations(messages=_transcript().messages),
        cast(LibraryPort, library),
        None,
        None,
        MediaFilter.parse([], []),
        None,
        FolderOutput(tmp_path, False),
        False,
        False,
    )
    with pytest.raises(MuseProblem) as caught:
        asyncio.run(operation)
    assert caught.value.problem.type.endswith("protocol-changed")
    assert library.calls == 2


def test_type_filter_downloads_only_matching_media(tmp_path: Path) -> None:
    library = _Library()
    out = FolderOutput(tmp_path, False)
    report = asyncio.run(
        save_chat_media(
            FakeConversations(messages=_transcript().messages),
            cast(LibraryPort, library),
            None,
            None,
            MediaFilter.parse(["video"], []),
            None,
            out,
            False,
            False,
        )
    )
    assert library.calls == 1
    assert len(report.saved) == 1


def test_budget_exhausted_mid_download_keeps_saved_files(tmp_path: Path) -> None:
    library = _Library(fail_at=3)
    out = FolderOutput(tmp_path, False)
    operation = save_chat_media(
        FakeConversations(messages=_transcript().messages),
        cast(LibraryPort, library),
        None,
        None,
        MediaFilter.parse([], []),
        None,
        out,
        False,
        False,
    )
    report = asyncio.run(operation)
    assert len(list(tmp_path.iterdir())) == 2
    assert report.failed == ()
    assert len(report.remaining) == 1
