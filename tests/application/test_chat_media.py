from datetime import UTC, datetime
from typing import cast

import pytest

from musectl.application.conversations import media_refs
from musectl.domain.conversation import MediaLink, Message, MessageRole, Transcript
from musectl.domain.media_filter import MediaFilter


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


from contextlib import asynccontextmanager
from pathlib import Path

from musectl.adapters.output import FolderOutput
from musectl.application.conversations import save_chat_media
from musectl.application.ports import LibraryPort
from musectl.domain.problem import rate_limited


class _Library:
    def __init__(self, fail_at: int | None = None) -> None:
        self.calls = 0
        self.fail_at = fail_at

    @asynccontextmanager
    async def session(self):
        yield self

    async def read_bytes(self, ref, max_bytes):
        self.calls += 1
        if self.calls == self.fail_at:
            raise rate_limited("request budget exhausted")
        return b"bytes"


def test_type_filter_downloads_only_matching_media(tmp_path: Path) -> None:
    import asyncio

    from musectl.domain.media_filter import MediaFilter
    from tests.fake_conversations import FakeConversations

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
    import asyncio

    from musectl.domain.media_filter import MediaFilter
    from musectl.domain.problem import MuseProblem
    from tests.fake_conversations import FakeConversations

    library = _Library(fail_at=3)
    out = FolderOutput(tmp_path, False)
    with pytest.raises(MuseProblem):
        asyncio.run(
            save_chat_media(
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
        )
    assert len(list(tmp_path.iterdir())) == 2
