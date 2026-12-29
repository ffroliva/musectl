from dataclasses import FrozenInstanceError

import pytest

from musectl.domain.media import MAX_BYTES, MediaKind, Turn, audio_format, media_format


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (b"ID3\x04rest", "mp3"),
        (b"\xff\xf3", "mp3"),
        (b"\xff\xf3\x64\x00", "mp3"),
        (b"\xff", None),
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", "wav"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", None),
        (b"OggS\x00", "ogg"),
        (b"\x00\x00\x00\x20ftypM4A ", "m4a"),
        (b"<!doctype html>", None),
        (b"\xff\xfb\x90\x00", "mp3"),
        (b"\xff\xf1\x50\x80", None),  # AAC in ADTS
        (b"\xff\xfe<\x00", None),  # a UTF-16 byte order mark
        (b"", None),
    ],
)
def test_audio_format_is_read_from_the_magic_bytes(data, expected):
    assert audio_format(data) == expected


@pytest.mark.parametrize(
    ("kind", "data", "expected"),
    [
        (MediaKind.IMAGE, b"\x89PNG\r\n\x1a\n", "png"),
        (MediaKind.IMAGE, b"\xff\xd8\xff\xe0", "jpeg"),
        (MediaKind.IMAGE, b"RIFF\x00\x00\x00\x00WEBP", "webp"),
        (MediaKind.IMAGE, b"\x00\x00\x00\x10ftypisom", None),
        (MediaKind.VIDEO, b"\x00\x00\x00\x10ftypisom", "mp4"),
        (MediaKind.VIDEO, b"\x89PNG\r\n\x1a\n", None),
        (MediaKind.AUDIO, b"ID3\x03\x00", "mp3"),
    ],
)
def test_media_format_reads_magic_bytes_for_each_kind(kind, data, expected):
    assert media_format(kind, data) == expected


def test_media_kind_limits_and_frozen_turn():
    assert (MediaKind.AUDIO, MediaKind.IMAGE, MediaKind.VIDEO) == (
        "audio",
        "image",
        "video",
    )
    assert MAX_BYTES == {
        MediaKind.AUDIO: 16 * 1024 * 1024,
        MediaKind.IMAGE: 16 * 1024 * 1024,
        MediaKind.VIDEO: 128 * 1024 * 1024,
    }
    turn = Turn("p", MediaKind.AUDIO, 10.0)
    with pytest.raises(FrozenInstanceError):
        turn.prompt = "other"  # type: ignore[misc]
