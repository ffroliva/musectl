"""Tests for message chunking and reassembly."""

import pytest

from musectl.adapters.noise import wire
from musectl.adapters.noise.wire import (
    MAX_CHUNK_PAYLOAD,
    MAX_CHUNKS,
    MAX_MESSAGE,
    MAX_PENDING_MESSAGES,
    NOISE_MAX_MESSAGE,
    TAG_SIZE,
    MessageTooLarge,
    Reassembler,
    WireError,
    field_bytes,
    field_varint,
    split_message,
)


def chunk(chunk_id: int, index: int, total: int, payload: bytes) -> bytes:
    return (
        field_varint(1, chunk_id)
        + field_varint(2, index)
        + field_varint(3, total)
        + field_bytes(4, payload)
    )


def test_split_message_matches_the_reference_bytes() -> None:
    assert split_message(b"abc", chunk_id=5) == [b"\x08\x05\x10\x00\x18\x01\x22\x03abc"]


def test_an_empty_message_is_one_chunk_with_an_empty_payload() -> None:
    assert split_message(b"", chunk_id=1) == [b"\x08\x01\x10\x00\x18\x01\x22\x00"]


def test_split_message_cuts_at_the_payload_limit() -> None:
    negative_two = b"\x08\xfe" + b"\xff" * 8 + b"\x01"
    first, second = split_message(b"x" * (MAX_CHUNK_PAYLOAD + 1), chunk_id=-2)
    assert first == negative_two + b"\x10\x00\x18\x02\x22\xd1\xff\x03" + b"x" * 65_489
    assert second == negative_two + b"\x10\x01\x18\x02\x22\x01x"


def test_split_message_draws_a_random_signed_chunk_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(wire.secrets, "randbits", lambda bits: 2**bits - 1)
    assert split_message(b"") == [
        b"\x08" + b"\xff" * 9 + b"\x01\x10\x00\x18\x01\x22\x00"
    ]


def test_the_largest_chunk_fits_in_one_noise_message() -> None:
    chunks = split_message(bytes(MAX_CHUNKS * MAX_CHUNK_PAYLOAD), chunk_id=-(2**63))
    assert len(chunks) == MAX_CHUNKS
    assert max(len(c) for c in chunks) + TAG_SIZE <= NOISE_MAX_MESSAGE


def test_the_chunk_limits_cannot_exceed_the_message_limit() -> None:
    assert MAX_CHUNKS * MAX_CHUNK_PAYLOAD <= MAX_MESSAGE


@pytest.mark.parametrize(
    "size",
    [MAX_CHUNKS * MAX_CHUNK_PAYLOAD + 1, MAX_MESSAGE + 1],
    ids=["chunks", "bytes"],
)
def test_split_message_refuses_oversized_messages(size: int) -> None:
    with pytest.raises(MessageTooLarge):
        split_message(bytes(size), chunk_id=1)


def test_a_single_chunk_message_is_returned_at_once() -> None:
    assert Reassembler().feed(chunk(9, 0, 1, b"hello")) == b"hello"


def test_chunks_reassemble_in_any_order() -> None:
    data = bytes(range(256)) * 600
    chunks = split_message(data, chunk_id=-7)
    assert len(chunks) == 3
    reassembler = Reassembler()
    assert reassembler.feed(chunks[2]) is None
    assert reassembler.feed(chunks[0]) is None
    assert reassembler.feed(chunks[1]) == data


def test_interleaved_messages_reassemble_independently() -> None:
    reassembler = Reassembler()
    assert reassembler.feed(chunk(1, 0, 2, b"a")) is None
    assert reassembler.feed(chunk(2, 1, 2, b"d")) is None
    assert reassembler.feed(chunk(2, 0, 2, b"c")) == b"cd"
    assert reassembler.feed(chunk(1, 1, 2, b"b")) == b"ab"


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(chunk(1, 0, 0, b""), id="total-zero"),
        pytest.param(chunk(1, 0, MAX_CHUNKS + 1, b""), id="total-above-limit"),
        pytest.param(chunk(1, 2, 2, b""), id="index-not-below-total"),
        pytest.param(
            chunk(1, 1, 2, bytes(MAX_CHUNK_PAYLOAD + 1)), id="payload-too-large"
        ),
        pytest.param(b"\x08", id="malformed"),
        pytest.param(b"\x0a\x00", id="chunk-id-wrong-wire-type"),
    ],
)
def test_invalid_chunks_are_refused(bad: bytes) -> None:
    reassembler_arg = Reassembler()
    with pytest.raises(WireError):
        reassembler_arg.feed(bad)


def test_an_invalid_chunk_drops_its_pending_message() -> None:
    reassembler = Reassembler()
    assert reassembler.feed(chunk(1, 0, 3, b"a")) is None
    chunk_arg = chunk(1, 5, 3, b"c")
    with pytest.raises(WireError):
        reassembler.feed(chunk_arg)
    assert reassembler.feed(chunk(1, 1, 3, b"b")) is None
    assert reassembler.feed(chunk(1, 2, 3, b"c")) is None


def test_a_duplicate_index_is_refused_and_drops_the_message() -> None:
    reassembler = Reassembler()
    assert reassembler.feed(chunk(1, 0, 2, b"a")) is None
    chunk_arg = chunk(1, 0, 2, b"a")
    with pytest.raises(WireError):
        reassembler.feed(chunk_arg)
    assert reassembler.feed(chunk(1, 1, 2, b"b")) is None


def test_a_changing_total_is_refused_and_drops_the_message() -> None:
    reassembler = Reassembler()
    assert reassembler.feed(chunk(1, 0, 2, b"a")) is None
    chunk_arg = chunk(1, 1, 3, b"b")
    with pytest.raises(WireError):
        reassembler.feed(chunk_arg)
    assert reassembler.feed(chunk(1, 1, 2, b"b")) is None


def test_the_number_of_pending_messages_is_bounded() -> None:
    reassembler = Reassembler()
    for chunk_id in range(MAX_PENDING_MESSAGES):
        assert reassembler.feed(chunk(chunk_id, 0, 2, b"x")) is None
    chunk_arg = chunk(MAX_PENDING_MESSAGES, 0, 2, b"x")
    with pytest.raises(WireError):
        reassembler.feed(chunk_arg)
    assert reassembler.feed(chunk(0, 1, 2, b"y")) == b"xy"
    assert reassembler.feed(chunk(MAX_PENDING_MESSAGES, 0, 2, b"x")) is None


def test_the_pending_bytes_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wire, "MAX_PENDING_BYTES", 10)
    reassembler = Reassembler()
    assert reassembler.feed(chunk(1, 0, 2, b"123456")) is None
    chunk_arg = chunk(2, 0, 2, b"123456")
    with pytest.raises(WireError):
        reassembler.feed(chunk_arg)
    assert reassembler.feed(chunk(1, 1, 2, b"7")) == b"1234567"
    assert reassembler.feed(chunk(2, 0, 2, b"123456")) is None
    chunk_arg = chunk(2, 1, 2, b"789012")
    with pytest.raises(WireError):
        reassembler.feed(chunk_arg)
    assert reassembler.feed(chunk(3, 0, 2, b"1234567890")) is None


def test_a_single_chunk_reusing_a_pending_id_is_refused() -> None:
    reassembler = Reassembler()
    assert reassembler.feed(chunk(7, 0, 2, b"a")) is None
    chunk_arg = chunk(7, 0, 1, b"x")
    with pytest.raises(WireError):
        reassembler.feed(chunk_arg)
