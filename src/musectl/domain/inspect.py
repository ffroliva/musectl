"""Read the format and size of an image or video from its own headers."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from musectl.domain.media import MediaKind


@dataclass(frozen=True)
class Info:
    format: str
    width: int
    height: int
    duration_seconds: float | None


def inspect(kind: MediaKind, data: bytes) -> Info | None:
    """What ``data`` holds, or None if it is not readable media of ``kind``."""
    if kind is MediaKind.IMAGE:
        return _png(data) or _jpeg(data) or _webp(data)
    if kind is MediaKind.VIDEO:
        return _mp4(data)
    return None


def _sized(
    format: str, width: int, height: int, duration: float | None = None
) -> Info | None:
    return Info(format, width, height, duration) if width and height else None


def _int(data: bytes, start: int, size: int) -> int:
    return int.from_bytes(data[start : start + size], "little")


def _png(data: bytes) -> Info | None:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return _sized(
        "png", int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    )


_SOF_MARKERS = frozenset(
    (
        0xC0,
        0xC1,
        0xC2,
        0xC3,
        0xC5,
        0xC6,
        0xC7,
        0xC9,
        0xCA,
        0xCB,
        0xCD,
        0xCE,
        0xCF,
    )
)


def _jpeg_marker(data: bytes, offset: int) -> tuple[int, int] | None:
    if data[offset] != 0xFF:
        return None
    while offset < len(data) and data[offset] == 0xFF:
        offset += 1
    if offset >= len(data):
        return None
    return data[offset], offset + 1


def _is_standalone_marker(marker: int) -> bool:
    return 0xD0 <= marker <= 0xD9


def _jpeg_length(data: bytes, offset: int) -> int | None:
    length = int.from_bytes(data[offset : offset + 2], "big")
    return length if 2 <= length <= len(data) - offset else None


def _jpeg_sof(data: bytes, offset: int, length: int) -> Info | None:
    if length < 7:
        return None
    return _sized(
        "jpeg",
        int.from_bytes(data[offset + 5 : offset + 7], "big"),
        int.from_bytes(data[offset + 3 : offset + 5], "big"),
    )


def _jpeg(data: bytes) -> Info | None:
    if data[:2] != b"\xff\xd8":
        return None
    offset = 2
    while offset < len(data):
        found = _jpeg_marker(data, offset)
        if found is None:
            return None
        marker, offset = found
        if _is_standalone_marker(marker):
            continue
        length = _jpeg_length(data, offset)
        if length is None:
            return None
        if marker in _SOF_MARKERS:
            return _jpeg_sof(data, offset, length)
        offset += length
    return None


def _vp8(data: bytes) -> Info | None:
    if len(data) < 30 or data[23:26] != b"\x9d\x01\x2a":
        return None
    return _sized("webp", _int(data, 26, 2) & 0x3FFF, _int(data, 28, 2) & 0x3FFF)


def _vp8l(data: bytes) -> Info | None:
    if len(data) < 25 or data[20] != 0x2F:
        return None
    bits = _int(data, 21, 4)
    return _sized("webp", (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1)


def _vp8x(data: bytes) -> Info | None:
    if len(data) < 30:
        return None
    return _sized("webp", _int(data, 24, 3) + 1, _int(data, 27, 3) + 1)


_WEBP_CHUNKS = {b"VP8 ": _vp8, b"VP8L": _vp8l, b"VP8X": _vp8x}


def _webp(data: bytes) -> Info | None:
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    reader = _WEBP_CHUNKS.get(data[12:16])
    return reader(data) if reader else None


def _boxes(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    """(type, body) of each MP4 box; ValueError on a size that does not fit."""
    offset = 0
    while offset + 8 <= len(data):
        size, header = int.from_bytes(data[offset : offset + 4], "big"), 8
        if size == 1:
            size, header = int.from_bytes(data[offset + 8 : offset + 16], "big"), 16
        elif size == 0:
            size = len(data) - offset
        if size < header or offset + size > len(data):
            raise ValueError
        yield data[offset + 4 : offset + 8], data[offset + header : offset + size]
        offset += size


def _mp4(data: bytes) -> Info | None:
    if data[4:8] != b"ftyp":
        return None
    width = height = 0
    duration: float | None = None
    try:
        for name, body in _moov_boxes(data):
            if name == b"mvhd":
                duration = _duration(body)
            elif name == b"trak" and not width:
                width, height = _trak_size(body)
    except ValueError:
        return None
    return _sized("mp4", width, height, duration)


def _moov_boxes(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    for kind, body in _boxes(data):
        if kind == b"moov":
            yield from _boxes(body)


def _trak_size(trak: bytes) -> tuple[int, int]:
    size = 0, 0
    for part, header in _boxes(trak):
        if part == b"tkhd":
            size = _track_size(header)
    return size


def _duration(mvhd: bytes) -> float | None:
    start, size = (20, 8) if mvhd[:1] == b"\x01" else (12, 4)
    if len(mvhd) < start + 4 + size:
        return None
    timescale = int.from_bytes(mvhd[start : start + 4], "big")
    ticks = int.from_bytes(mvhd[start + 4 : start + 4 + size], "big")
    return ticks / timescale if timescale else None


def _track_size(tkhd: bytes) -> tuple[int, int]:
    """Width and height (16.16 fixed point); zeros if the box is short."""
    start = 88 if tkhd[:1] == b"\x01" else 76
    if len(tkhd) < start + 8:
        return 0, 0
    # shortcut: the rotation matrix is ignored; read it if Muse ever rotates a track.
    return (
        int.from_bytes(tkhd[start : start + 2], "big"),
        int.from_bytes(tkhd[start + 4 : start + 6], "big"),
    )
