"""What one Muse turn asks for, and how to recognise what came back."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from musectl.domain.conversation import ChatChoice, ChatTarget, ConversationId


class MediaKind(StrEnum):
    AUDIO = "audio"
    IMAGE = "image"
    VIDEO = "video"


MAX_BYTES: dict[MediaKind, int] = {
    MediaKind.AUDIO: 16 * 1024 * 1024,
    MediaKind.IMAGE: 16 * 1024 * 1024,
    # A 30 s clip measured 50.8 MB. The capture read 160 MiB, but at 192 MiB the
    # browser driver ran out of memory.
    MediaKind.VIDEO: 128 * 1024 * 1024,
}


def extension_of(format: str | None) -> str:
    """Return the conventional filename extension for a detected format."""
    if format is None:
        return "bin"
    return "jpg" if format == "jpeg" else format


@dataclass(frozen=True)
class Turn:
    """One prompt to send, and the media it must produce."""

    prompt: str
    kind: MediaKind
    deadline_s: float
    files: tuple[Path, ...] = ()
    chat: ChatTarget = ChatChoice.MAIN


@dataclass(frozen=True)
class Generated:
    """The media one turn produced, and the chat it went to."""

    data: bytes
    # The side chat's id: the one named, or the one a new chat got; None for main
    # or when the page did not show the new chat's id.
    chat: ConversationId | None = None


def audio_format(data: bytes) -> str | None:
    """The audio container of ``data`` by its magic bytes, or None."""
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"OggS":
        return "ogg"
    if data[4:8] == b"ftyp":
        return "m4a"
    # A frame header is 11 set bits, then the layer: 0x02 is Layer III.
    if data[:3] == b"ID3" or (
        len(data) > 1 and data[0] == 0xFF and data[1] & 0xE6 == 0xE2
    ):
        return "mp3"
    return None


def _image_format(data: bytes) -> str | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def media_format(kind: MediaKind, data: bytes) -> str | None:
    """The container of ``data`` for ``kind`` by its magic bytes, or None."""
    if kind is MediaKind.AUDIO:
        return audio_format(data)
    if kind is MediaKind.IMAGE:
        return _image_format(data)
    return "mp4" if data[4:8] == b"ftyp" else None
