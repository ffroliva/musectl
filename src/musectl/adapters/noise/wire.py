"""Protocol Buffers field codec, service frames and message chunking for the Noise transport."""

from __future__ import annotations

from collections.abc import Iterator

# --- Protocol Buffers field codec -------------------------------------------------------------

VARINT, FIXED64, LENGTH, FIXED32 = 0, 1, 2, 5
_FIXED_SIZE = {FIXED64: 8, FIXED32: 4}
_U64 = 1 << 64
_MAX_FIELD_NUMBER = (1 << 29) - 1


class WireError(ValueError):
    """Raised for malformed input or input that breaks a size limit."""


def encode_varint(value: int) -> bytes:
    """Encode an integer as a varint; negative values use 64-bit two's complement."""
    if not -(1 << 63) <= value < _U64:
        raise WireError(f"{value} does not fit in 64 bits")
    if value < 0:
        value += _U64
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def as_int64(value: int) -> int:
    """Reinterpret an unsigned 64-bit varint value as a signed int64."""
    return value - _U64 if value >= 1 << 63 else value


def _tag(number: int, wire_type: int) -> bytes:
    return encode_varint(number << 3 | wire_type)


def field_varint(number: int, value: int) -> bytes:
    return _tag(number, VARINT) + encode_varint(value)


def field_bytes(number: int, value: bytes) -> bytes:
    return _tag(number, LENGTH) + encode_varint(len(value)) + value


def field_text(number: int, value: str) -> bytes:
    return field_bytes(number, value.encode())


def field_bool(number: int, value: bool) -> bytes:
    return field_varint(number, int(value))


def _read_varint(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise WireError("truncated varint")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            if result >= _U64:
                raise WireError("varint exceeds 64 bits")
            return result, pos
    raise WireError("varint is longer than 10 bytes")


def iter_fields(data: bytes) -> Iterator[tuple[int, int, int | bytes]]:
    """Yield (number, wire type, value); fixed-width values are yielded as raw bytes."""
    pos = 0
    while pos < len(data):
        key, pos = _read_varint(data, pos)
        number, wire_type = key >> 3, key & 7
        if not 1 <= number <= _MAX_FIELD_NUMBER:
            raise WireError(f"invalid field number {number}")
        if wire_type == VARINT:
            value, pos = _read_varint(data, pos)
            yield number, wire_type, value
            continue
        if wire_type == LENGTH:
            size, pos = _read_varint(data, pos)
        elif wire_type in _FIXED_SIZE:
            size = _FIXED_SIZE[wire_type]
        else:
            raise WireError(f"unsupported wire type {wire_type}")
        end = pos + size
        if end > len(data):
            raise WireError(f"field {number} is truncated")
        yield number, wire_type, data[pos:end]
        pos = end
