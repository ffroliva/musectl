from dataclasses import FrozenInstanceError

import pytest

from musectl.domain.inspect import Info, inspect
from musectl.domain.media import MediaKind, extension_of

IMAGE, VIDEO = MediaKind.IMAGE, MediaKind.VIDEO


@pytest.mark.parametrize(
    ("format", "extension"), [("jpeg", "jpg"), (None, "bin"), ("webp", "webp")]
)
def test_extension_of(format, extension):
    assert extension_of(format) == extension


def le(value: int, size: int) -> bytes:
    return value.to_bytes(size, "little")


def be(value: int, size: int = 4) -> bytes:
    return value.to_bytes(size, "big")


def png(width: int, height: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + be(13) + b"IHDR" + be(width) + be(height)


def jpeg(width: int, height: int) -> bytes:
    return (
        b"\xff\xd8\xff\xc0\x00\x11\x08"
        + be(height, 2)
        + be(width, 2)
        + bytes(9)
        + b"\xff\xd9"
    )


def webp(chunk: bytes, body: bytes) -> bytes:
    payload = b"WEBP" + chunk + le(len(body), 4) + body
    return b"RIFF" + le(len(payload), 4) + payload


def vp8(width: int, height: int) -> bytes:
    # The top two bits of each dimension are a scaling hint, not size.
    body = b"\0\0\0\x9d\x01\x2a" + le(width | 0x4000, 2) + le(height | 0x8000, 2)
    return webp(b"VP8 ", body)


def vp8l(width: int, height: int) -> bytes:
    return webp(b"VP8L", b"\x2f" + le((width - 1) | (height - 1) << 14, 4))


def vp8x(width: int, height: int) -> bytes:
    return webp(b"VP8X", bytes(4) + le(width - 1, 3) + le(height - 1, 3))


def box(kind: bytes, body: bytes) -> bytes:
    return be(len(body) + 8) + kind + body


FTYP = box(b"ftyp", b"isom" + bytes(4))


def mvhd(timescale: int, duration: int, version: int = 0) -> bytes:
    wide = 8 if version else 4
    times = bytes(2 * wide) + be(timescale) + be(duration, wide)
    return box(b"mvhd", bytes([version]) + bytes(3) + times + bytes(80))


def tkhd(width: int, height: int, version: int = 0) -> bytes:
    head = bytes([version]) + bytes(3) + bytes(84 if version else 72)
    return box(b"tkhd", head + be(width << 16) + be(height << 16))


def mp4(*boxes: bytes) -> bytes:
    # moov after mdat, as encoders without "faststart" write it.
    return FTYP + box(b"mdat", bytes(32)) + box(b"moov", b"".join(boxes))


def movie(width: int = 720, height: int = 1280, version: int = 0) -> bytes:
    sound = box(b"trak", tkhd(0, 0, version))
    picture = box(b"trak", tkhd(width, height, version))
    return mp4(mvhd(1000, 5500, version), sound, picture)


@pytest.mark.parametrize(
    ("data", "format"),
    [(png(640, 360), "png"), (jpeg(640, 360), "jpeg")]
    + [(build(640, 360), "webp") for build in (vp8, vp8l, vp8x)],
    ids=["png", "jpeg", "vp8", "vp8l", "vp8x"],
)
def test_image_size_comes_from_the_header(data, format):
    assert inspect(IMAGE, data) == Info(format, 640, 360, None)


@pytest.mark.parametrize("version", [0, 1])
def test_video_size_and_duration_come_from_the_movie_boxes(version):
    assert inspect(VIDEO, movie(version=version)) == Info("mp4", 720, 1280, 5.5)


def test_64_bit_and_open_ended_box_sizes_are_read():
    moov = box(b"moov", mvhd(10, 40) + box(b"trak", tkhd(16, 9)))
    wide = be(1) + b"mdat" + be(24, 8) + bytes(8)
    assert inspect(VIDEO, FTYP + wide + moov) == Info("mp4", 16, 9, 4.0)
    open_ended = be(0) + moov[4:]
    assert inspect(VIDEO, FTYP + open_ended) == Info("mp4", 16, 9, 4.0)


@pytest.mark.parametrize("header", [b"", mvhd(0, 100), box(b"mvhd", b"\0")])
def test_an_unreadable_duration_is_unknown(header):
    data = mp4(header, box(b"trak", tkhd(16, 9)))
    assert inspect(VIDEO, data) == Info("mp4", 16, 9, None)


@pytest.mark.parametrize(
    ("kind", "data"),
    [
        (IMAGE, png(640, 360)),
        (IMAGE, vp8(640, 360)),
        (IMAGE, vp8l(640, 360)),
        (IMAGE, vp8x(640, 360)),
        (VIDEO, movie()),
        (VIDEO, movie(version=1)),
    ],
    ids=["png", "vp8", "vp8l", "vp8x", "mp4", "mp4-v1"],
)
def test_every_truncation_is_refused(kind, data):
    assert [n for n in range(len(data)) if inspect(kind, data[:n]) is not None] == []


@pytest.mark.parametrize(
    "data",
    [
        *[jpeg(640, 360)[:n] for n in range(len(jpeg(640, 360)))],
        b"\xff\xd8\xff\xc0\x00\x00",
        b"\xff\xd8\xff\xc0\xff\xff",
        b"\xff\xd8" + b"\xff" * 10000,
    ],
    ids=["truncated"] * len(jpeg(640, 360)) + ["zero-segment", "past-end", "ff-run"],
)
def test_hostile_jpeg_headers_are_bounded_and_return_none(data):
    inspect(IMAGE, data)


@pytest.mark.parametrize(
    "data",
    [
        b"\xff\xd8\x00\x00\x00\x00",
        b"\xff\xd8\xff\xff\xff\xe0\x00",
        b"\xff\xd8\xff\xc0\x00\x05\x00\x00\x00",
        b"\xff\xd8\xff\xe0\x00\x04\x00\x00",
    ],
    ids=["missing-ff", "short-after-ff-pad", "short-sof", "no-sof"],
)
def test_malformed_jpeg_segments_return_none(data):
    assert inspect(IMAGE, data) is None


def test_jpeg_skips_padding_standalone_markers_and_non_sof_segments():
    data = (
        b"\xff\xd8" + b"\xff\xff\xd0" + b"\xff\xe0\x00\x04\x00\x00" + jpeg(640, 360)[2:]
    )
    assert inspect(IMAGE, data) == Info("jpeg", 640, 360, None)


def test_mp4_keeps_first_sized_track_and_skips_non_tkhd_boxes():
    first = box(
        b"trak", box(b"mdia", b"ignored") + tkhd(640, 360) + box(b"mdia", bytes(100))
    )
    second = box(b"trak", tkhd(1280, 720))
    data = mp4(mvhd(1000, 2000), first, second)
    assert inspect(VIDEO, data) == Info("mp4", 640, 360, 2.0)


@pytest.mark.parametrize(
    "marker",
    [0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF],
)
def test_all_jpeg_sof_markers_are_recognised(marker):
    sof = bytes([0xFF, marker]) + be(7, 2) + bytes([8]) + be(360, 2) + be(640, 2)
    assert inspect(IMAGE, b"\xff\xd8" + sof) == Info("jpeg", 640, 360, None)


@pytest.mark.parametrize("marker", [0xC4, 0xC8, 0xCC])
def test_non_sof_jpeg_markers_in_c0_range_are_skipped(marker):
    other = bytes([0xFF, marker]) + be(7, 2) + bytes([8]) + be(111, 2) + be(222, 2)
    assert inspect(IMAGE, b"\xff\xd8" + other) is None


@pytest.mark.parametrize("marker", [0xD0, 0xD7, 0xD8, 0xD9])
def test_standalone_jpeg_markers_do_not_consume_a_length(marker):
    data = b"\xff\xd8\xff" + bytes([marker]) + jpeg(640, 360)[2:]
    assert inspect(IMAGE, data) == Info("jpeg", 640, 360, None)


def test_jpeg_edge_cases_and_exact_lengths():
    # Exact 2-byte empty segment before exact 7-byte SOF segment.
    exact = b"\xff\xd8\xff\xe0\x00\x02\xff\xc0\x00\x07\x08\x01\x68\x02\x80"
    assert inspect(IMAGE, exact) == Info("jpeg", 640, 360, None)
    # Non-standalone marker 0xDA (just above 0xD9) consumes its length.
    with_da = b"\xff\xd8\xff\xda\x00\x04\x00\x00" + jpeg(640, 360)[2:]
    assert inspect(IMAGE, with_da) == Info("jpeg", 640, 360, None)
    # Missing 0xFF prefix before SOF bytes must fail, not read the SOF.
    assert inspect(IMAGE, b"\xff\xd8\xc0\x00\x07\x08\x01\x68\x02\x80") is None
    # Segment length < 2 must fail even if valid SOF follows immediately.
    assert inspect(IMAGE, b"\xff\xd8\xff\xe0\x00\x01" + jpeg(640, 360)[2:]) is None
    # SOF with length 6 must fail even when trailing bytes look like dimensions.
    assert inspect(IMAGE, b"\xff\xd8\xff\xc0\x00\x06\x08\x01\x68\x02\x80") is None
    # SOF declaring length 9 when only 7 bytes remain must fail (past end of buffer).
    assert inspect(IMAGE, b"\xff\xd8\xff\xc0\x00\x09\x08\x01\x68\x02\x80") is None
    # Missing SOI header must fail even when valid SOF starts at byte 2.
    assert inspect(IMAGE, b"XX" + jpeg(640, 360)[2:]) is None


def test_wide_and_odd_image_dimensions_and_webp_signature_checks():
    assert inspect(IMAGE, png(0x01020304, 0x05060708) + b"\xff") == Info(
        "png", 0x01020304, 0x05060708, None
    )
    assert inspect(IMAGE, vp8(641, 361) + b"\xff") == Info("webp", 641, 361, None)
    assert inspect(IMAGE, vp8l(1025, 1025) + b"\xff") == Info("webp", 1025, 1025, None)
    assert inspect(IMAGE, vp8x(70_000, 70_000) + b"\xff") == Info(
        "webp", 70_000, 70_000, None
    )
    assert inspect(IMAGE, b"XXXX\x00\x00\x00\x00WEBPVP8X" + bytes(20)) is None
    assert inspect(IMAGE, b"RIFF\x00\x00\x00\x00XXXXVP8X" + bytes(20)) is None


def test_mp4_exact_box_and_header_boundaries():
    # Exact 8-byte empty box and exact 16-byte 64-bit box before moov.
    exact_mvhd_v0 = box(b"mvhd", bytes(12) + be(0x01000000) + be(0x02000000))
    exact_tkhd_v0 = box(
        b"tkhd", bytes(76) + be((640 << 16) | 0xFFFF) + be((360 << 16) | 0xFFFF)
    )
    moov_v0 = box(b"moov", exact_mvhd_v0 + box(b"trak", exact_tkhd_v0))
    wide_empty = be(1) + b"mdat" + be(16, 8)
    assert inspect(VIDEO, FTYP + box(b"free", b"") + wide_empty + moov_v0) == Info(
        "mp4", 640, 360, 2.0
    )

    # Exact v1 mvhd and tkhd with no trailing padding.
    exact_mvhd_v1 = box(
        b"mvhd", b"\x01" + bytes(19) + be(0x01000000) + be(0x03000000, 8)
    )
    exact_tkhd_v1 = box(
        b"tkhd",
        b"\x01" + bytes(87) + be((720 << 16) | 0xFFFF) + be((1280 << 16) | 0xFFFF),
    )
    assert inspect(VIDEO, mp4(exact_mvhd_v1, box(b"trak", exact_tkhd_v1))) == Info(
        "mp4", 720, 1280, 3.0
    )

    # One byte short mvhd -> unknown duration; one byte short tkhd -> no size.
    short_mvhd = box(b"mvhd", bytes(12) + be(10) + be(40)[:-1])
    assert inspect(VIDEO, mp4(short_mvhd, box(b"trak", exact_tkhd_v0))) == Info(
        "mp4", 640, 360, None
    )
    short_tkhd = box(b"tkhd", bytes(76) + be(640 << 16) + be(360 << 16)[:-1])
    assert inspect(VIDEO, mp4(exact_mvhd_v0, box(b"trak", short_tkhd))) is None

    # Track with no tkhd or short tkhd is skipped; first track with non-zero width is kept,
    # so a 16x0 track followed by a valid track still returns None.
    assert inspect(VIDEO, mp4(box(b"trak", box(b"mdia", b"x")))) is None
    assert inspect(
        VIDEO, mp4(exact_mvhd_v0, box(b"trak", short_tkhd), box(b"trak", exact_tkhd_v0))
    ) == Info("mp4", 640, 360, 2.0)
    assert (
        inspect(
            VIDEO,
            mp4(exact_mvhd_v0, box(b"trak", tkhd(16, 0)), box(b"trak", exact_tkhd_v0)),
        )
        is None
    )

    # 64-bit moov box parses body at offset 16; oversized 64-bit size fails.
    moov_body = exact_mvhd_v0 + box(b"trak", exact_tkhd_v0)
    wide_moov = be(1) + b"moov" + be(16 + len(moov_body), 8) + moov_body
    assert inspect(VIDEO, FTYP + wide_moov) == Info("mp4", 640, 360, 2.0)
    bad_hi = be(1) + b"mdat" + be((1 << 56) + 16, 8)
    assert inspect(VIDEO, FTYP + bad_hi + moov_v0) is None
    assert inspect(VIDEO, FTYP + be(1) + b"mdat" + be(15, 8) + bytes(16)) is None
    assert inspect(VIDEO, be(16) + b"xxxx" + bytes(8) + moov_v0) is None
    # Corrupt boxes after a valid moov must still fail the whole inspection.
    assert inspect(VIDEO, FTYP + moov_v0 + be(100) + b"free") is None
    assert inspect(VIDEO, FTYP + moov_v0 + be(4) + b"free") is None
    # Trailing 7-byte non-box chunk after a valid moov is ignored.
    assert inspect(VIDEO, FTYP + moov_v0 + b"\x00\x00\x00\x09xxx") == Info(
        "mp4", 640, 360, 2.0
    )

    info = Info("mp4", 1, 1, None)
    with pytest.raises(FrozenInstanceError):
        info.width = 2  # type: ignore[misc]


@pytest.mark.parametrize(
    ("kind", "data"),
    [
        (IMAGE, b"ID3fake-mp3"),
        (IMAGE, movie()),
        (IMAGE, webp(b"ICCP", bytes(16))),
        (IMAGE, webp(b"VP8 ", bytes(10))),
        (IMAGE, webp(b"VP8L", bytes(5))),
        (IMAGE, png(0, 360)),
        (VIDEO, vp8x(640, 360)),
        (VIDEO, FTYP),
        (VIDEO, mp4(mvhd(10, 40), box(b"trak", tkhd(0, 0)))),
        (VIDEO, mp4(box(b"trak", tkhd(16, 0)))),
        (VIDEO, mp4(box(b"trak", box(b"tkhd", b"\0")))),
        (VIDEO, FTYP + be(4) + b"moov" + bytes(16)),
        (MediaKind.AUDIO, movie()),
    ],
)
def test_other_or_odd_bytes_are_not_that_kind(kind, data):
    assert inspect(kind, data) is None
