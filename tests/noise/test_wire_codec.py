"""Tests for the Protocol Buffers field codec."""

import pytest

from musectl.adapters.noise.wire import (
    WireError,
    as_int64,
    encode_varint,
    field_bool,
    field_bytes,
    field_text,
    field_varint,
    iter_fields,
)


@pytest.mark.parametrize(
    ("value", "encoded"),
    [
        (0, b"\x00"),
        (1, b"\x01"),
        (127, b"\x7f"),
        (128, b"\x80\x01"),
        (300, b"\xac\x02"),
        (2**64 - 1, b"\xff" * 9 + b"\x01"),
        (-1, b"\xff" * 9 + b"\x01"),
    ],
)
def test_encode_varint_matches_the_reference_vectors(
    value: int, encoded: bytes
) -> None:
    assert encode_varint(value) == encoded


@pytest.mark.parametrize("value", [2**64, -(2**63) - 1])
def test_encode_varint_refuses_values_outside_64_bits(value: int) -> None:
    with pytest.raises(WireError):
        encode_varint(value)


def test_as_int64_maps_unsigned_values_to_signed() -> None:
    assert as_int64(5) == 5
    assert as_int64(2**63 - 1) == 2**63 - 1
    assert as_int64(2**63) == -(2**63)
    assert as_int64(2**64 - 5) == -5


def test_field_encoders_match_the_reference_vectors() -> None:
    assert field_varint(1, 150) == b"\x08\x96\x01"
    assert field_varint(1, -5) == b"\x08\xfb" + b"\xff" * 8 + b"\x01"
    assert field_bytes(2, b"hi") == b"\x12\x02hi"
    assert field_bytes(2, b"") == b"\x12\x00"
    assert field_text(3, "é") == b"\x1a\x02\xc3\xa9"
    assert field_bool(4, True) == b"\x20\x01"
    assert field_bool(4, False) == b"\x20\x00"
    assert field_varint(16, 1) == b"\x80\x01\x01"


def test_negative_varint_round_trips() -> None:
    encoded = field_varint(1, -5)
    assert len(encoded) == 11
    [(number, wire_type, value)] = list(iter_fields(encoded))
    assert (number, wire_type) == (1, 0)
    assert isinstance(value, int)
    assert as_int64(value) == -5


def test_iter_fields_yields_every_wire_type() -> None:
    data = (
        b"\x08\x96\x01"
        + b"\x12\x02hi"
        + b"\x1d\x01\x02\x03\x04"
        + b"\x21\x01\x02\x03\x04\x05\x06\x07\x08"
    )
    assert list(iter_fields(data)) == [
        (1, 0, 150),
        (2, 2, b"hi"),
        (3, 5, b"\x01\x02\x03\x04"),
        (4, 1, b"\x01\x02\x03\x04\x05\x06\x07\x08"),
    ]


def test_iter_fields_of_empty_input_yields_nothing() -> None:
    assert list(iter_fields(b"")) == []


def test_iter_fields_skips_over_fixed_width_fields() -> None:
    data = b"\x0d\x00\x00\x00\x00" + b"\x11" + b"\x00" * 8
    assert [number for number, _, _ in iter_fields(data)] == [1, 2]


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"\x80", id="truncated-tag-varint"),
        pytest.param(b"\x08", id="missing-varint-value"),
        pytest.param(b"\x08\x80", id="truncated-varint-value"),
        pytest.param(b"\x0a\x05abc", id="truncated-length-delimited"),
        pytest.param(b"\x0a", id="missing-length"),
        pytest.param(b"\x0d\x00\x00", id="truncated-fixed32"),
        pytest.param(b"\x09\x00\x00\x00", id="truncated-fixed64"),
        pytest.param(b"\x0b", id="wire-type-3"),
        pytest.param(b"\x0c", id="wire-type-4"),
        pytest.param(b"\x0e", id="wire-type-6"),
        pytest.param(b"\x0f", id="wire-type-7"),
        pytest.param(b"\x00\x00", id="field-number-0"),
        pytest.param(b"\x80\x80\x80\x80\x10\x00", id="field-number-above-limit"),
        pytest.param(
            b"\x08" + b"\xff" * 10 + b"\x01", id="varint-longer-than-10-bytes"
        ),
        pytest.param(b"\x08" + b"\xff" * 9 + b"\x7f", id="varint-above-64-bits"),
    ],
)
def test_iter_fields_refuses_malformed_input(data: bytes) -> None:
    with pytest.raises(WireError):
        list(iter_fields(data))
