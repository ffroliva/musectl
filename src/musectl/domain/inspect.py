"""Read the format, size and completeness of media from its own bytes."""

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
    """What ``data`` holds, or None if it is not complete readable media of ``kind``."""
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
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    if int.from_bytes(data[8:12], "big") < 13 or not _png_reaches_iend(data):
        return None
    return _sized(
        "png", int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    )


def _png_reaches_iend(data: bytes) -> bool:
    offset = 8
    while offset + 12 <= len(data):
        length = int.from_bytes(data[offset : offset + 4], "big")
        chunk_type = data[offset + 4 : offset + 8]
        end = offset + 12 + length
        if end > len(data):
            return False
        if chunk_type == b"IEND":
            return length == 0
        offset = end
    return False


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
    return marker == 0x01 or 0xD0 <= marker <= 0xD8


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


def _jpeg_scan(data: bytes, offset: int) -> int | None:
    """Advance past entropy-coded scan data to the next non-stuffed, non-RST marker."""
    while offset < len(data):
        pos = data.find(b"\xff", offset)
        if pos == -1:
            return None
        after = pos + 1
        while after < len(data) and data[after] == 0xFF:
            after += 1
        if after >= len(data):
            return None
        code = data[after]
        if code == 0x00 or 0xD0 <= code <= 0xD7:
            offset = after + 1
            continue
        return pos
    return None


def _jpeg_segment(
    data: bytes, marker: int, offset: int, info: Info | None
) -> tuple[int, Info | None] | None:
    length = _jpeg_length(data, offset)
    if length is None:
        return None
    if marker in _SOF_MARKERS:
        sof = _jpeg_sof(data, offset, length)
        if sof is None:
            return None
        info = info or sof
    offset += length
    if marker == 0xDA:
        next_offset = _jpeg_scan(data, offset)
        if next_offset is None:
            return None
        offset = next_offset
    return offset, info


def _jpeg(data: bytes) -> Info | None:
    if data[:2] != b"\xff\xd8":
        return None
    offset = 2
    info: Info | None = None
    while offset < len(data):
        found = _jpeg_marker(data, offset)
        if found is None:
            return None
        marker, offset = found
        if marker == 0xD9:
            return info
        if _is_standalone_marker(marker):
            continue
        if marker == 0x00:
            return None
        step = _jpeg_segment(data, marker, offset, info)
        if step is None:
            return None
        offset, info = step
    return None


def _vp8(body: bytes) -> Info | None:
    if len(body) < 10 or body[3:6] != b"\x9d\x01\x2a":
        return None
    return _sized("webp", _int(body, 6, 2) & 0x3FFF, _int(body, 8, 2) & 0x3FFF)


def _vp8l(body: bytes) -> Info | None:
    if len(body) < 5 or body[0] != 0x2F:
        return None
    bits = _int(body, 1, 4)
    return _sized("webp", (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1)


def _vp8x(body: bytes) -> Info | None:
    if len(body) < 10:
        return None
    return _sized("webp", _int(body, 4, 3) + 1, _int(body, 7, 3) + 1)


_WEBP_CHUNKS = {b"VP8 ": _vp8, b"VP8L": _vp8l, b"VP8X": _vp8x}


def _webp_chunks_complete(data: bytes, limit: int) -> bool:
    offset = 12
    while offset < limit:
        if offset + 8 > limit:
            return False
        size = _int(data, offset + 4, 4)
        end = offset + 8 + size + (size & 1)
        if end > limit:
            return False
        offset = end
    return offset == limit


def _webp(data: bytes) -> Info | None:
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    riff_size = _int(data, 4, 4)
    limit = riff_size + 8
    if riff_size < 12 or limit > len(data) or not _webp_chunks_complete(data, limit):
        return None
    reader = _WEBP_CHUNKS.get(data[12:16])
    if reader is None:
        return None
    first_size = _int(data, 16, 4)
    return reader(data[20 : 20 + first_size])


_MP3_BITRATES: dict[int, tuple[int, ...]] = {
    3: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0),
    2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0),
    0: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0),
}
_MP3_SAMPLE_RATES: dict[int, tuple[int, ...]] = {
    3: (44100, 48000, 32000),
    2: (22050, 24000, 16000),
    0: (11025, 12000, 8000),
}


def is_complete_mp3(data: bytes) -> bool:
    """Whether ``data`` holds whole MPEG 1/2/2.5 Layer III frames to the end."""
    offset = _skip_id3v2(data)
    if offset is None:
        return False
    frames = 0
    expected: int | None = None
    while offset < len(data) and _is_mpeg_sync(data, offset):
        frame = _mp3_frame(data, offset)
        if frame is None:
            return False
        frame_len, xing_offset = frame
        if offset + frame_len > len(data):
            return False
        if frames == 0:
            expected = _xing_frames(data, offset, frame_len, xing_offset)
        offset += frame_len
        frames += 1
    if frames == 0 or (expected is not None and frames < expected):
        return False
    return _mp3_tail_is_tags(data, offset)


def _skip_id3v2(data: bytes) -> int | None:
    offset = 0
    while data[offset : offset + 3] == b"ID3":
        if offset + 10 > len(data):
            return None
        major, revision, flags = data[offset + 3], data[offset + 4], data[offset + 5]
        size_bytes = data[offset + 6 : offset + 10]
        if major == 0xFF or revision == 0xFF or any(b & 0x80 for b in size_bytes):
            return None
        size = (
            (size_bytes[0] << 21)
            | (size_bytes[1] << 14)
            | (size_bytes[2] << 7)
            | size_bytes[3]
        )
        footer = 10 if major == 4 and flags & 0x10 else 0
        end = offset + 10 + size + footer
        if end > len(data):
            return None
        offset = end
    return offset


def _is_mpeg_sync(data: bytes, offset: int) -> bool:
    return (
        offset + 1 < len(data)
        and data[offset] == 0xFF
        and (data[offset + 1] & 0xE0) == 0xE0
    )


def _xing_offset(version: int, h1: int, h3: int) -> int:
    mono = ((h3 >> 6) & 0x03) == 3
    side_info = (17 if mono else 32) if version == 3 else (9 if mono else 17)
    crc = 2 if (h1 & 0x01) == 0 else 0
    return 4 + crc + side_info


def _mp3_frame(data: bytes, offset: int) -> tuple[int, int] | None:
    if offset + 4 > len(data):
        return None
    h1, h2, h3 = data[offset + 1], data[offset + 2], data[offset + 3]
    version = (h1 >> 3) & 0x03
    layer = (h1 >> 1) & 0x03
    if layer != 1 or version not in _MP3_BITRATES:
        return None
    bitrate = _MP3_BITRATES[version][(h2 >> 4) & 0x0F]
    rate_index = (h2 >> 2) & 0x03
    if bitrate == 0 or rate_index == 3:
        return None
    sample_rate = _MP3_SAMPLE_RATES[version][rate_index]
    padding = (h2 >> 1) & 0x01
    coef = 144 if version == 3 else 72
    frame_len = (coef * bitrate * 1000) // sample_rate + padding
    return frame_len, _xing_offset(version, h1, h3)


def _xing_frames(
    data: bytes, frame_start: int, frame_len: int, xing_offset: int
) -> int | None:
    pos = frame_start + xing_offset
    frame_end = frame_start + frame_len
    if pos + 8 > frame_end or data[pos : pos + 4] not in (b"Xing", b"Info"):
        return None
    flags = int.from_bytes(data[pos + 4 : pos + 8], "big")
    if not (flags & 0x01) or pos + 12 > frame_end:
        return None
    return int.from_bytes(data[pos + 8 : pos + 12], "big")


def _mp3_tail_is_tags(data: bytes, offset: int) -> bool:
    end = len(data)
    while offset < end:
        next_end = _strip_trailing_tag(data, offset, end)
        if next_end is not None:
            end = next_end
            continue
        next_offset = _skip_ape_header_only(data, offset, end)
        if next_offset is not None:
            offset = next_offset
            continue
        return False
    return True


def _strip_trailing_tag(data: bytes, offset: int, end: int) -> int | None:
    if end - offset >= 128 and data[end - 128 : end - 125] == b"TAG":
        new_end = end - 128
        if new_end - offset >= 227 and data[new_end - 227 : new_end - 223] == b"TAG+":
            return new_end - 227
        return new_end
    return _strip_ape_footer(data, offset, end)


def _strip_ape_footer(data: bytes, offset: int, end: int) -> int | None:
    if end - offset < 32 or data[end - 32 : end - 24] != b"APETAGEX":
        return None
    tag_size = _int(data, end - 20, 4)
    flags = _int(data, end - 12, 4)
    if (flags & 0x20000000) != 0 or tag_size < 32:
        return None
    has_header = bool(flags & 0x80000000)
    total = tag_size + (32 if has_header else 0)
    if total > end - offset:
        return None
    if has_header and data[end - total : end - total + 8] != b"APETAGEX":
        return None
    return end - total


def _skip_ape_header_only(data: bytes, offset: int, end: int) -> int | None:
    if end - offset < 32 or data[offset : offset + 8] != b"APETAGEX":
        return None
    tag_size = _int(data, offset + 12, 4)
    flags = _int(data, offset + 20, 4)
    if (flags & 0x20000000) == 0:
        return None
    total = 32 + tag_size
    return offset + total if offset + total <= end else None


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
