"""Tests for the service frame envelopes."""

import dataclasses
import inspect

import pytest

from musectl.adapters.noise.wire import (
    AppRequest,
    AppResponse,
    BodyChunk,
    Header,
    Reset,
    ServiceFrame,
    WireError,
    decode_request_envelope,
    decode_response_envelope,
    encode_request_envelope,
    encode_response_envelope,
)

GET_REQUEST = AppRequest("GET", "/x", (Header("a", "b"),))
GET_ENVELOPE = (
    b"\x08\x00"  # service = 0
    b"\x12\x17"  # frame
    b"\x08\x01"  # stream id 1
    b"\x12\x13"  # app request
    b"\x0a\x03GET"
    b"\x12\x02/x"
    b"\x1a\x06\x0a\x01a\x12\x01b"
    b"\x28\x01"
)
POST_ENVELOPE = (
    b"\x08\x00\x12\x13\x08\x01\x12\x0f\x0a\x03GET\x12\x02/x\x22\x02hi\x28\x00"
)
RESPONSE_FRAME = ServiceFrame(7, AppResponse(200, (Header("k", "v"),), b"ok", True))
RESPONSE_ENVELOPE = (
    b"\x0a\x15\x08\x07\x1a\x11\x08\xc8\x01\x12\x06\x0a\x01k\x12\x01v\x1a\x02ok\x20\x01"
)
CHUNK_FRAME = ServiceFrame(3, BodyChunk(b"xy", True))
CHUNK_ENVELOPE = b"\x0a\x0a\x08\x03\x22\x06\x0a\x02xy\x10\x01"
RESET_FRAME = ServiceFrame(-1, Reset(2, "no"))
RESET_ENVELOPE = b"\x0a\x13\x08" + b"\xff" * 9 + b"\x01" + b"\x2a\x06\x08\x02\x12\x02no"


def test_request_envelope_matches_the_reference_bytes() -> None:
    assert encode_request_envelope(1, GET_REQUEST) == GET_ENVELOPE


def test_request_envelope_writes_a_non_empty_body_and_a_false_end_flag() -> None:
    request = AppRequest("GET", "/x", body=b"hi", end_body=False)
    assert encode_request_envelope(1, request) == POST_ENVELOPE


def test_request_envelope_offers_no_service_choice() -> None:
    parameters = list(inspect.signature(encode_request_envelope).parameters)
    assert parameters == ["stream_id", "request"]


def test_request_envelope_decodes_on_the_server_side() -> None:
    assert decode_request_envelope(GET_ENVELOPE) == (0, ServiceFrame(1, GET_REQUEST))
    other_service = b"\x08\x02" + GET_ENVELOPE[2:]
    assert decode_request_envelope(other_service)[0] == 2


@pytest.mark.parametrize(
    ("frame", "envelope"),
    [
        (RESPONSE_FRAME, RESPONSE_ENVELOPE),
        (CHUNK_FRAME, CHUNK_ENVELOPE),
        (RESET_FRAME, RESET_ENVELOPE),
    ],
)
def test_response_envelope_round_trips_the_reference_bytes(
    frame: ServiceFrame, envelope: bytes
) -> None:
    assert encode_response_envelope(frame) == envelope
    assert decode_response_envelope(envelope) == frame


def test_response_envelope_omits_an_empty_body() -> None:
    frame = ServiceFrame(1, AppResponse(204, (), b"", True))
    assert (
        encode_response_envelope(frame)
        == b"\x0a\x09\x08\x01\x1a\x05\x08\xcc\x01\x20\x01"
    )


def test_decoding_skips_unknown_fields() -> None:
    envelope = (
        b"\x0a\x10"
        b"\x08\x03"
        b"\x4a\x01z"  # unknown frame field 9, length-delimited
        b"\x22\x09\x0a\x02xy"
        b"\x7d\x00\x00\x00\x00"  # unknown chunk field 15, fixed32
        b"\x18\x05"  # unknown envelope field 3, varint
    )
    assert decode_response_envelope(envelope) == ServiceFrame(
        3, BodyChunk(b"xy", False)
    )


def test_missing_fields_take_their_default_values() -> None:
    assert decode_response_envelope(b"\x0a\x04\x08\x01\x12\x00") == ServiceFrame(
        1, AppRequest("", "", (), b"", False)
    )


def test_the_last_occurrence_of_a_scalar_field_wins() -> None:
    envelope = b"\x0a\x06\x08\x01\x08\x02\x22\x00"
    assert decode_response_envelope(envelope) == ServiceFrame(2, BodyChunk(b"", False))


@pytest.mark.parametrize(
    "envelope",
    [
        pytest.param(b"", id="missing-frame"),
        pytest.param(b"\x18\x01", id="only-unknown-fields"),
        pytest.param(b"\x0a\x02\x12\x00", id="missing-stream-id"),
        pytest.param(b"\x0a\x02\x08\x01", id="missing-event"),
        pytest.param(b"\x0a\x06\x08\x01\x12\x00\x1a\x00", id="two-events"),
        pytest.param(b"\x0a\x07\x08\x01\x2a\x03\x12\x01\xff", id="non-utf8-text"),
        pytest.param(b"\x0a\x04\x0a\x00\x12\x00", id="stream-id-wrong-wire-type"),
        pytest.param(b"\x08\x01", id="frame-wrong-wire-type"),
        pytest.param(b"\x0a\x04\x08\x01\x22\x05", id="truncated-event"),
        pytest.param(b"\x0a\x04\x08\x01\x12\x02\x1a\x05", id="nested-length-overrun"),
    ],
)
def test_malformed_response_envelopes_are_refused(envelope: bytes) -> None:
    with pytest.raises(WireError):
        decode_response_envelope(envelope)


def test_request_envelope_without_a_frame_is_refused() -> None:
    with pytest.raises(WireError):
        decode_request_envelope(b"\x08\x00")


def test_frames_are_immutable(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        monkeypatch.setattr(GET_REQUEST, "verb", "POST")


def test_text_that_cannot_be_encoded_is_a_wire_error() -> None:
    app_request_arg = AppRequest("GET", "/x", (Header("\ud800", ""),))
    with pytest.raises(WireError):
        encode_request_envelope(1, app_request_arg)


@pytest.mark.parametrize("status", [-1, 2**64])
def test_out_of_range_status_is_refused(status: int) -> None:
    frame = ServiceFrame(1, AppResponse(status, (), b"", True))
    with pytest.raises(WireError):
        encode_response_envelope(frame)
