"""Protocol Buffers codec, service frames and message chunking for the Noise transport."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

# --- Protocol Buffers field codec ---------------------------------------------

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


# --- Service frames -----------------------------------------------------------

_DAEMON_SERVICE = 0
_Fields = dict[int, list[tuple[int, int | bytes]]]


@dataclass(frozen=True, slots=True)
class Header:
    key: str
    value: str


@dataclass(frozen=True, slots=True)
class AppRequest:
    verb: str
    path: str
    headers: tuple[Header, ...] = ()
    body: bytes = b""
    end_body: bool = True


@dataclass(frozen=True, slots=True)
class AppResponse:
    status: int
    headers: tuple[Header, ...]
    body: bytes
    end_body: bool


@dataclass(frozen=True, slots=True)
class BodyChunk:
    data: bytes
    end: bool


@dataclass(frozen=True, slots=True)
class Reset:
    code: int
    reason: str


@dataclass(frozen=True, slots=True)
class ServiceFrame:
    stream_id: int
    event: AppRequest | AppResponse | BodyChunk | Reset


def _scan(data: bytes) -> _Fields:
    fields: _Fields = {}
    for number, wire_type, value in iter_fields(data):
        fields.setdefault(number, []).append((wire_type, value))
    return fields


def _of_type(fields: _Fields, number: int, wire_type: int) -> list[int | bytes]:
    entries = fields.get(number, [])
    if any(found != wire_type for found, _ in entries):
        raise WireError(f"field {number} has the wrong wire type")
    return [value for _, value in entries]


def _int(fields: _Fields, number: int) -> int:
    values = [v for v in _of_type(fields, number, VARINT) if isinstance(v, int)]
    return values[-1] if values else 0


def _blobs(fields: _Fields, number: int) -> list[bytes]:
    return [v for v in _of_type(fields, number, LENGTH) if isinstance(v, bytes)]


def _blob(fields: _Fields, number: int) -> bytes:
    values = _blobs(fields, number)
    return values[-1] if values else b""


def _text(fields: _Fields, number: int) -> str:
    try:
        return _blob(fields, number).decode()
    except UnicodeDecodeError as exc:
        raise WireError(f"field {number} is not valid UTF-8") from exc


def _required_blob(fields: _Fields, number: int, name: str) -> bytes:
    values = _blobs(fields, number)
    if not values:
        raise WireError(f"missing {name}")
    return values[-1]


def _encode_headers(number: int, headers: tuple[Header, ...]) -> bytes:
    return b"".join(
        field_bytes(number, field_text(1, h.key) + field_text(2, h.value))
        for h in headers
    )


def _decode_headers(fields: _Fields, number: int) -> tuple[Header, ...]:
    return tuple(
        Header(_text(f, 1), _text(f, 2)) for f in map(_scan, _blobs(fields, number))
    )


def _optional_body(number: int, body: bytes) -> bytes:
    return field_bytes(number, body) if body else b""


def _encode_event(event: AppRequest | AppResponse | BodyChunk | Reset) -> bytes:
    if isinstance(event, AppRequest):
        return field_bytes(
            2,
            field_text(1, event.verb)
            + field_text(2, event.path)
            + _encode_headers(3, event.headers)
            + _optional_body(4, event.body)
            + field_bool(5, event.end_body),
        )
    if isinstance(event, AppResponse):
        return field_bytes(
            3,
            field_varint(1, event.status)
            + _encode_headers(2, event.headers)
            + _optional_body(3, event.body)
            + field_bool(4, event.end_body),
        )
    if isinstance(event, BodyChunk):
        return field_bytes(4, field_bytes(1, event.data) + field_bool(2, event.end))
    return field_bytes(5, field_varint(1, event.code) + field_text(2, event.reason))


def _encode_frame(frame: ServiceFrame) -> bytes:
    return field_varint(1, frame.stream_id) + _encode_event(frame.event)


def _decode_event(
    number: int, f: _Fields
) -> AppRequest | AppResponse | BodyChunk | Reset:
    if number == 2:
        return AppRequest(
            _text(f, 1),
            _text(f, 2),
            _decode_headers(f, 3),
            _blob(f, 4),
            bool(_int(f, 5)),
        )
    if number == 3:
        return AppResponse(
            _int(f, 1), _decode_headers(f, 2), _blob(f, 3), bool(_int(f, 4))
        )
    if number == 4:
        return BodyChunk(_blob(f, 1), bool(_int(f, 2)))
    return Reset(_int(f, 1), _text(f, 2))


def _decode_frame(data: bytes) -> ServiceFrame:
    fields = _scan(data)
    if 1 not in fields:
        raise WireError("frame has no stream id")
    present = [number for number in (2, 3, 4, 5) if number in fields]
    if len(present) != 1:
        raise WireError("frame must carry exactly one event")
    [number] = present
    event = _decode_event(number, _scan(_required_blob(fields, number, "event")))
    return ServiceFrame(as_int64(_int(fields, 1)), event)


def encode_request_envelope(stream_id: int, request: AppRequest) -> bytes:
    """Encode a client request; the envelope always addresses the daemon service."""
    frame = _encode_frame(ServiceFrame(stream_id, request))
    return field_varint(1, _DAEMON_SERVICE) + field_bytes(2, frame)


def decode_request_envelope(data: bytes) -> tuple[int, ServiceFrame]:
    """Decode a client envelope into (service, frame), as the server side reads it."""
    fields = _scan(data)
    return _int(fields, 1), _decode_frame(_required_blob(fields, 2, "frame"))


def encode_response_envelope(frame: ServiceFrame) -> bytes:
    return field_bytes(1, _encode_frame(frame))


def decode_response_envelope(data: bytes) -> ServiceFrame:
    return _decode_frame(_required_blob(_scan(data), 1, "frame"))
