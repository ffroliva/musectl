"""Noise_XX_25519_AESGCM_SHA256 initiator: vectors, round trips, sizes and failure modes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from musectl.adapters.noise.crypto import (
    PROTOCOL_NAME,
    CipherState,
    DecryptError,
    HandshakeError,
    Initiator,
    NonceExhausted,
    client_hello_payload,
)
from tests.noise.noise_responder import Responder

VECTORS = Path(__file__).with_name("vectors") / "noise_xx_25519_aesgcm_sha256.json"
HELLO = client_hello_payload(bytes(range(32)))


def _load() -> list[dict[str, Any]]:
    document = json.loads(VECTORS.read_text(encoding="utf-8"))
    assert document["protocol_name"] == PROTOCOL_NAME.decode()
    return document["vectors"]


def _key(hex_key: str) -> X25519PrivateKey:
    return X25519PrivateKey.from_private_bytes(bytes.fromhex(hex_key))


def _handshake(
    initiator: Initiator, responder: Responder
) -> tuple[CipherState, CipherState, CipherState, CipherState]:
    responder.read_first(initiator.first_message(HELLO))
    initiator.read_second(responder.second_message(bytes(70)))
    responder.read_third(initiator.third_message())
    return *initiator.finish(), *responder.finish()


@pytest.mark.parametrize("vector", _load(), ids=lambda v: v["name"])
def test_vectors_match(vector: dict[str, Any]) -> None:
    prologue = bytes.fromhex(vector["prologue"])
    initiator = Initiator(
        prologue,
        ephemeral=_key(vector["initiator_ephemeral"]),
        static=_key(vector["initiator_static"]),
    )
    responder = Responder(
        prologue,
        ephemeral=_key(vector["responder_ephemeral"]),
        static=_key(vector["responder_static"]),
    )
    first, second, third = (
        (bytes.fromhex(m["payload"]), bytes.fromhex(m["ciphertext"]))
        for m in vector["handshake"]
    )
    assert initiator.first_message(first[0]) == first[1]
    assert responder.read_first(first[1]) == first[0]
    assert responder.second_message(second[0]) == second[1]
    assert initiator.read_second(second[1]) == second[0]
    assert initiator.third_message(third[0]) == third[1]
    assert responder.read_third(third[1]) == third[0]

    i_send, i_recv = initiator.finish()
    r_send, r_recv = responder.finish()
    for message in vector["transport"]["initiator_to_responder"]:
        payload, ciphertext = (
            bytes.fromhex(message["payload"]),
            bytes.fromhex(message["ciphertext"]),
        )
        assert i_send.encrypt(b"", payload) == ciphertext
        assert r_recv.decrypt(b"", ciphertext) == payload
    for message in vector["transport"]["responder_to_initiator"]:
        payload, ciphertext = (
            bytes.fromhex(message["payload"]),
            bytes.fromhex(message["ciphertext"]),
        )
        assert r_send.encrypt(b"", payload) == ciphertext
        assert i_recv.decrypt(b"", ciphertext) == payload


def test_round_trip_with_test_responder() -> None:
    i_send, i_recv, r_send, r_recv = _handshake(Initiator(b"p"), Responder(b"p"))
    for index in range(3):
        assert (
            r_recv.decrypt(b"", i_send.encrypt(b"", b"up %d" % index))
            == b"up %d" % index
        )
        assert (
            i_recv.decrypt(b"", r_send.encrypt(b"", b"down %d" % index))
            == b"down %d" % index
        )
    assert i_send.counter == r_send.counter == 3


def test_message_sizes_match_observed() -> None:
    initiator, responder = Initiator(), Responder()
    first = initiator.first_message(HELLO)
    responder.read_first(first)
    second = responder.second_message(bytes(70))
    initiator.read_second(second)
    assert (len(first), len(second), len(initiator.third_message())) == (66, 166, 64)


def test_client_hello_payload_layout() -> None:
    assert b"\x0a\x20" + bytes(range(32)) == HELLO
    with pytest.raises(ValueError, match="32"):
        client_hello_payload(bytes(31))


def test_out_of_order_calls_raise() -> None:
    initiator_arg = Initiator()
    with pytest.raises(HandshakeError):
        initiator_arg.read_second(bytes(166))
    initiator_arg = Initiator()
    with pytest.raises(HandshakeError):
        initiator_arg.third_message()
    initiator_arg = Initiator()
    with pytest.raises(HandshakeError):
        initiator_arg.finish()
    initiator = Initiator()
    initiator.first_message(b"")
    with pytest.raises(HandshakeError):
        initiator.first_message(b"")


def test_short_second_message_raises() -> None:
    initiator = Initiator()
    initiator.first_message(HELLO)
    with pytest.raises(HandshakeError, match="short"):
        initiator.read_second(bytes(95))
    with pytest.raises(HandshakeError):
        initiator.read_second(bytes(166))


def test_tampered_ciphertext_raises() -> None:
    initiator, responder = Initiator(), Responder()
    responder.read_first(initiator.first_message(HELLO))
    second = bytearray(responder.second_message(bytes(70)))
    second[-1] ^= 1
    with pytest.raises(DecryptError):
        initiator.read_second(bytes(second))


def test_nonce_layout() -> None:
    key = bytes(range(32))
    state = CipherState(key)
    state.encrypt(b"", b"first")
    expected = AESGCM(key).encrypt(b"\x00" * 11 + b"\x01", b"second", b"ad")
    assert state.encrypt(b"ad", b"second") == expected
    assert state.counter == 2


def test_nonce_exhaustion() -> None:
    sender, receiver = CipherState(bytes(32)), CipherState(bytes(32))
    sender._counter = receiver._counter = 2**64 - 1  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(NonceExhausted):
        sender.encrypt(b"", b"x")
    with pytest.raises(NonceExhausted):
        receiver.decrypt(b"", bytes(17))


def test_empty_cipher_state_passes_data_through() -> None:
    state = CipherState()
    assert state.encrypt(b"ad", b"plain") == b"plain"
    assert state.decrypt(b"ad", b"plain") == b"plain"


def test_zero_dh_rejected() -> None:
    initiator = Initiator()
    initiator.first_message(HELLO)
    with pytest.raises(HandshakeError, match="Diffie-Hellman"):
        initiator.read_second(bytes(166))


def test_repr_hides_keys() -> None:
    ephemeral, static = X25519PrivateKey.generate(), X25519PrivateKey.generate()
    initiator = Initiator(ephemeral=ephemeral, static=static)
    key = bytes(range(1, 33))
    secrets = [k.private_bytes_raw().hex() for k in (ephemeral, static)] + [key.hex()]
    text = repr(initiator) + repr(CipherState(key))
    assert not any(secret in text for secret in secrets)
    assert "CipherState" in text
    assert "Initiator" in text


def test_a_failed_handshake_step_ends_the_handshake() -> None:
    initiator, responder = Initiator(), Responder()
    responder.read_first(initiator.first_message(HELLO))
    second = bytearray(responder.second_message(bytes(70)))
    second[-1] ^= 1
    with pytest.raises(DecryptError):
        initiator.read_second(bytes(second))
    with pytest.raises(HandshakeError):
        initiator.third_message()
    with pytest.raises(HandshakeError):
        initiator.finish()


def test_a_failed_decrypt_does_not_use_up_the_nonce() -> None:
    key = bytes(range(32))
    sender, receiver = CipherState(key), CipherState(key)
    good = sender.encrypt(b"", b"payload")
    with pytest.raises(DecryptError):
        receiver.decrypt(b"", good[:-1] + bytes([good[-1] ^ 1]))
    assert receiver.counter == 0
    assert receiver.decrypt(b"", good) == b"payload"


def test_the_last_usable_nonce_still_works() -> None:
    state = CipherState(bytes(32))
    state._counter = 2**64 - 2  # pyright: ignore[reportPrivateUsage]
    state.encrypt(b"", b"x")
    with pytest.raises(NonceExhausted):
        state.encrypt(b"", b"x")
