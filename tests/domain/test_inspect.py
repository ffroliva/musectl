from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from musectl.domain.inspect import Info, inspect, is_complete_mp3
from musectl.domain.media import MediaKind, extension_of

IMAGE, VIDEO = MediaKind.IMAGE, MediaKind.VIDEO
ASSETS = Path(__file__).resolve().parents[2] / "docs" / "assets"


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
    ihdr = be(13) + b"IHDR" + be(width) + be(height) + bytes(5) + bytes(4)
    iend = be(0) + b"IEND" + b"\xae\x42\x60\x82"
    return b"\x89PNG\r\n\x1a\n" + ihdr + iend


def jpeg(width: int, height: int) -> bytes:
    return (
        b"\xff\xd8\xff\xc0\x00\x11\x08"
        + be(height, 2)
        + be(width, 2)
        + bytes(10)
        + b"\xff\xd9"
    )


def webp(chunk: bytes, body: bytes) -> bytes:
    pad = b"\x00" if len(body) % 2 else b""
    payload = b"WEBP" + chunk + le(len(body), 4) + body + pad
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
        (IMAGE, jpeg(640, 360)),
        (IMAGE, vp8(640, 360)),
        (IMAGE, vp8l(640, 360)),
        (IMAGE, vp8x(640, 360)),
        (VIDEO, movie()),
        (VIDEO, movie(version=1)),
    ],
    ids=["png", "jpeg", "vp8", "vp8l", "vp8x", "mp4", "mp4-v1"],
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
    assert inspect(IMAGE, b"\xff\xd8" + sof + b"\xff\xd9") == Info(
        "jpeg", 640, 360, None
    )


@pytest.mark.parametrize("marker", [0xC4, 0xC8, 0xCC])
def test_non_sof_jpeg_markers_in_c0_range_are_skipped(marker):
    other = bytes([0xFF, marker]) + be(7, 2) + bytes([8]) + be(111, 2) + be(222, 2)
    assert inspect(IMAGE, b"\xff\xd8" + other + b"\xff\xd9") is None


@pytest.mark.parametrize("marker", [0x01, 0xD0, 0xD7, 0xD8])
def test_standalone_jpeg_markers_do_not_consume_a_length(marker):
    data = b"\xff\xd8\xff" + bytes([marker]) + jpeg(640, 360)[2:]
    assert inspect(IMAGE, data) == Info("jpeg", 640, 360, None)


def test_jpeg_eoi_before_sof_ends_the_image():
    assert inspect(IMAGE, b"\xff\xd8\xff\xd9" + jpeg(640, 360)[2:]) is None


def test_jpeg_edge_cases_and_exact_lengths():
    # Exact 2-byte empty segment before exact 7-byte SOF segment.
    exact = b"\xff\xd8\xff\xe0\x00\x02\xff\xc0\x00\x07\x08\x01\x68\x02\x80\xff\xd9"
    assert inspect(IMAGE, exact) == Info("jpeg", 640, 360, None)
    # Non-standalone marker 0xDA (just above 0xD9) consumes its length.
    with_da = b"\xff\xd8\xff\xda\x00\x04\x00\x00" + jpeg(640, 360)[2:]
    assert inspect(IMAGE, with_da) == Info("jpeg", 640, 360, None)
    # Missing 0xFF prefix before SOF bytes must fail, not read the SOF.
    assert inspect(IMAGE, b"\xff\xd8\xc0\x00\x07\x08\x01\x68\x02\x80\xff\xd9") is None
    # Segment length < 2 must fail even if valid SOF follows immediately.
    assert inspect(IMAGE, b"\xff\xd8\xff\xe0\x00\x01" + jpeg(640, 360)[2:]) is None
    # SOF with length 6 must fail even when trailing bytes look like dimensions.
    assert (
        inspect(IMAGE, b"\xff\xd8\xff\xc0\x00\x06\x08\x01\x68\x02\x80\xff\xd9") is None
    )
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


@pytest.mark.parametrize(
    ("name", "expected_format"),
    [
        ("social.png", "png"),
        ("examples/bridge.webp", "webp"),
        ("examples/lighthouse.webp", "webp"),
    ],
)
def test_real_image_samples_pass_whole_and_with_trailing_bytes_and_fail_cut(
    name: str, expected_format: str
) -> None:
    data = (ASSETS / name).read_bytes()
    whole = inspect(IMAGE, data)
    assert whole is not None
    assert whole.format == expected_format
    assert inspect(IMAGE, data + b"trailing-bytes") == whole
    assert inspect(IMAGE, data[:-1]) is None
    assert inspect(IMAGE, data[: len(data) // 2]) is None


def test_cut_png_without_iend_is_refused() -> None:
    header_only = b"\x89PNG\r\n\x1a\n" + be(13) + b"IHDR" + be(640) + be(360) + bytes(9)
    assert inspect(IMAGE, header_only) is None


def test_cut_webp_shorter_than_riff_size_or_unpadded_odd_chunk_is_refused() -> None:
    # RIFF declares 30 bytes of payload (38 total), but data is truncated.
    body = b"\0\0\0\x9d\x01\x2a" + le(640, 2) + le(360, 2)
    cut = b"RIFF" + le(30, 4) + b"WEBP" + b"VP8 " + le(18, 4) + body
    assert inspect(IMAGE, cut) is None

    # Odd chunk (3 bytes) followed by another chunk needs a 1-byte pad to align.
    vp8x_body = bytes(4) + le(639, 3) + le(359, 3)
    odd_chunk = b"ICCP" + le(3, 4) + b"abc" + b"\x00"
    tail_chunk = b"VP8 " + le(10, 4) + body
    payload = (
        b"WEBP" + b"VP8X" + le(len(vp8x_body), 4) + vp8x_body + odd_chunk + tail_chunk
    )
    padded = b"RIFF" + le(len(payload), 4) + payload
    assert inspect(IMAGE, padded) == Info("webp", 640, 360, None)
    assert inspect(IMAGE, padded[:-1]) is None

    # Odd chunk missing its pad byte inside RIFF size is refused.
    bad_payload = b"WEBP" + b"VP8L" + le(5, 4) + b"\x2f" + le(639 | (359 << 14), 4)
    unpadded = b"RIFF" + le(len(bad_payload), 4) + bad_payload
    assert inspect(IMAGE, unpadded) is None


def test_jpeg_walks_exif_thumbnails_stuffed_scans_progressive_scans_and_tem() -> None:
    thumb = (
        b"\xff\xd8\xff\xc0\x00\x0b\x08"
        + be(16, 2)
        + be(16, 2)
        + b"\x01\x01\x11\x00\xff\xd9"
    )
    exif = b"\xff\xe1" + be(len(thumb) + 2, 2) + thumb
    sof = b"\xff\xc2\x00\x0b\x08" + be(360, 2) + be(640, 2) + b"\x01\x01\x11\x00"
    tem = b"\xff\x01"
    scan1 = b"\xff\xda\x00\x04\x00\x00\x12\xff\x00\x34\xff\xd0\x56"
    dht = b"\xff\xc4\x00\x04\x00\x00"
    scan2 = b"\xff\xda\x00\x04\x00\x00\x78\xff\xff\x00\x9a"
    whole = b"\xff\xd8" + exif + tem + sof + scan1 + dht + scan2 + b"\xff\xd9"

    assert inspect(IMAGE, whole) == Info("jpeg", 640, 360, None)
    assert inspect(IMAGE, whole + b"trailing-bytes") == Info("jpeg", 640, 360, None)
    # Cut after EXIF thumbnail's EOI (before main EOI) or mid-scan is refused.
    assert inspect(IMAGE, whole[:-2]) is None
    assert inspect(IMAGE, whole[:-1]) is None
    assert inspect(IMAGE, b"\xff\xd8" + exif + sof + scan1) is None
    # Cut inside scan with trailing 0xFF is refused.
    assert inspect(IMAGE, b"\xff\xd8" + sof + b"\xff\xda\x00\x04\x00\x00\xff") is None


def _mp3_frame_bytes(
    *,
    version: int = 0,
    bitrate_idx: int = 1,
    rate_idx: int = 1,
    padding: int = 0,
    mono: bool = True,
    crc: bool = False,
) -> bytes:
    bitrates = {
        3: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0),
        2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0),
        0: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0),
    }
    rates = {
        3: (44100, 48000, 32000),
        2: (22050, 24000, 16000),
        0: (11025, 12000, 8000),
    }
    coef = 144 if version == 3 else 72
    length = (coef * bitrates[version][bitrate_idx] * 1000) // rates[version][
        rate_idx
    ] + padding
    h1 = 0xE0 | (version << 3) | (1 << 1) | (0 if crc else 1)
    h2 = (bitrate_idx << 4) | (rate_idx << 2) | (padding << 1)
    h3 = (3 << 6) if mono else 0
    return bytes([0xFF, h1, h2, h3]) + bytes(length - 4)


def _xing_frame(
    tag: bytes, flags: int, count: int, *, version: int = 2, crc: bool = False
) -> bytes:
    frame = bytearray(
        _mp3_frame_bytes(
            version=version, bitrate_idx=12, rate_idx=1, mono=True, crc=crc
        )
    )
    pos = 4 + (2 if crc else 0) + (17 if version == 3 else 9)
    frame[pos : pos + 12] = tag + be(flags, 4) + be(count, 4)
    return bytes(frame)


def _ape_tag(*, with_header: bool, with_footer: bool = True) -> bytes:
    body = b"item-body-bytes"
    size = len(body) + (32 if with_footer else 0)
    header_flag = 0x80000000 if with_header else 0
    no_footer_flag = 0 if with_footer else 0x40000000
    header = (
        b"APETAGEX"
        + le(2000, 4)
        + le(size, 4)
        + le(1, 4)
        + le(header_flag | no_footer_flag | 0x20000000, 4)
        + bytes(8)
    )
    footer = (
        b"APETAGEX"
        + le(2000, 4)
        + le(size, 4)
        + le(1, 4)
        + le(header_flag | no_footer_flag, 4)
        + bytes(8)
    )
    return (header if with_header else b"") + body + (footer if with_footer else b"")


@pytest.mark.parametrize("name", ["voices/boat.mp3", "voices/harbour-lights.mp3"])
def test_real_mp3_samples_pass_whole_and_fail_cut_or_trailing_garbage(
    name: str,
) -> None:
    data = (ASSETS / name).read_bytes()
    assert is_complete_mp3(data) is True
    assert is_complete_mp3(data[:-1]) is False
    assert is_complete_mp3(data[:-768]) is False
    assert is_complete_mp3(data[:100]) is False
    assert is_complete_mp3(data + b"trailing-bytes") is False


@pytest.mark.parametrize(
    ("version", "bitrate_idx", "rate_idx", "padding"),
    [(3, 9, 0, 0), (3, 9, 0, 1), (2, 12, 1, 0), (0, 1, 1, 0)],
    ids=["mpeg1", "mpeg1-pad", "mpeg2", "mpeg2.5"],
)
def test_mp3_versions_pass_whole_and_fail_every_truncation(
    version: int, bitrate_idx: int, rate_idx: int, padding: int
) -> None:
    frame = _mp3_frame_bytes(
        version=version, bitrate_idx=bitrate_idx, rate_idx=rate_idx, padding=padding
    )
    assert is_complete_mp3(frame) is True
    assert [n for n in range(len(frame)) if is_complete_mp3(frame[:n])] == []


def test_mp3_id3v24_footer_and_xing_info_frame_counts() -> None:
    frame = _mp3_frame_bytes(version=2, bitrate_idx=12, rate_idx=1)
    id3v24_footer = (
        b"ID3\x04\x00\x10\x00\x00\x00\x04body" + b"3DI\x04\x00\x10\x00\x00\x00\x04"
    )
    assert is_complete_mp3(id3v24_footer + frame) is True
    assert is_complete_mp3(id3v24_footer[:-1] + frame) is False

    # Xing/Info with FRAMES_FLAG: stated == present (inclusive) and stated+1 == present (LAME).
    xing = _xing_frame(b"Xing", 0x01, 2)
    assert is_complete_mp3(xing + frame) is True
    assert is_complete_mp3(xing + frame + frame) is True
    assert is_complete_mp3(xing) is False

    # Missing frame-count flag (bytes flag 0x02 only): next 4 bytes are not a frame count.
    info_no_count = _xing_frame(b"Info", 0x02, 9999)
    assert is_complete_mp3(info_no_count) is True

    # CRC shifts Xing offset by 2 bytes.
    xing_crc = _xing_frame(b"Info", 0x01, 2, crc=True)
    assert is_complete_mp3(xing_crc) is False
    assert is_complete_mp3(xing_crc + frame) is True


def test_mp3_trailing_id3v1_and_ape_tags_pass_while_other_trailing_bytes_fail() -> None:
    frame = _mp3_frame_bytes()
    id3v1 = b"TAG" + bytes(125)
    ape_v2 = _ape_tag(with_header=True)
    ape_v1 = _ape_tag(with_header=False)
    ape_header_only = _ape_tag(with_header=True, with_footer=False)

    assert is_complete_mp3(frame + id3v1) is True
    assert is_complete_mp3(frame + ape_v2) is True
    assert is_complete_mp3(frame + ape_v1) is True
    assert is_complete_mp3(frame + ape_v2 + id3v1) is True
    assert is_complete_mp3(frame + id3v1 + ape_v2) is True
    assert is_complete_mp3(frame + ape_header_only) is True

    assert is_complete_mp3(frame + id3v1[:-1]) is False
    assert is_complete_mp3(frame + ape_v2[:-1]) is False
    assert is_complete_mp3(frame + b"junk") is False
    assert is_complete_mp3(frame + b"junk" + id3v1) is False
    assert is_complete_mp3(b"ID3\x03\x00\x00\x00\x00\x00\x00") is False
    assert is_complete_mp3(b"ID3fake-mp3") is False
