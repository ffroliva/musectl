"""Noise_XX_25519_AESGCM_SHA256 handshake, initiator role (Noise Protocol Framework, rev. 34)."""

from __future__ import annotations

import hashlib
import hmac

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PROTOCOL_NAME = b"Noise_XX_25519_AESGCM_SHA256"
DHLEN = 32
TAGLEN = 16
_MAX_NONCE = 2**64 - 1  # reserved by the specification, never used to encrypt


class HandshakeError(ValueError):
    """The handshake cannot continue; the session must be discarded."""


class NonceExhausted(HandshakeError):
    """The cipher state has used every nonce it may use."""


class DecryptError(HandshakeError):
    """A ciphertext failed authentication."""


def client_hello_payload(nonce: bytes) -> bytes:
    """Encode the first handshake payload, protobuf ``{1: bytes(32)}``."""
    if len(nonce) != 32:
        raise ValueError("the client hello nonce must be 32 bytes")
    return b"\x0a\x20" + nonce


def public_bytes(key: X25519PrivateKey) -> bytes:
    return key.public_key().public_bytes_raw()


def dh(private: X25519PrivateKey, public: bytes) -> bytes:
    """X25519 agreement; a low-order public key (all-zero shared secret) is refused."""
    try:
        return private.exchange(X25519PublicKey.from_public_bytes(public))
    except ValueError as error:
        raise HandshakeError("invalid Diffie-Hellman public key") from error


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def _hkdf(chaining_key: bytes, ikm: bytes) -> tuple[bytes, bytes]:
    # Two outputs only: the third serves pre-shared keys, which XX does not use.
    temp = _hmac(chaining_key, ikm)
    first = _hmac(temp, b"\x01")
    return first, _hmac(temp, first + b"\x02")


class CipherState:
    """AES-256-GCM with a 64-bit counter nonce; without a key it passes data through."""

    def __init__(self, key: bytes | None = None) -> None:
        self._aead = AESGCM(key) if key is not None else None
        self._counter = 0

    @property
    def counter(self) -> int:
        return self._counter

    def __repr__(self) -> str:
        return f"CipherState(keyed={self._aead is not None}, counter={self._counter})"

    def _nonce(self) -> bytes:
        if self._counter >= _MAX_NONCE:
            raise NonceExhausted("nonce space exhausted")
        return bytes(4) + self._counter.to_bytes(8, "big")

    def encrypt(self, ad: bytes, plaintext: bytes) -> bytes:
        if self._aead is None:
            return plaintext
        ciphertext = self._aead.encrypt(self._nonce(), plaintext, ad)
        self._counter += 1
        return ciphertext

    def decrypt(self, ad: bytes, ciphertext: bytes) -> bytes:
        """A failed decryption leaves the counter unchanged (Noise rev. 34, 5.1)."""
        if self._aead is None:
            return ciphertext
        try:
            plaintext = self._aead.decrypt(self._nonce(), ciphertext, ad)
        except InvalidTag as error:
            raise DecryptError("ciphertext failed authentication") from error
        self._counter += 1
        return plaintext


class SymmetricState:
    """Chaining key, handshake hash and the handshake cipher state."""

    def __init__(self, prologue: bytes) -> None:
        self.h = PROTOCOL_NAME.ljust(32, b"\x00")
        self.ck = self.h
        self.cipher = CipherState()
        self.mix_hash(prologue)

    def mix_hash(self, data: bytes) -> None:
        self.h = hashlib.sha256(self.h + data).digest()

    def mix_key(self, ikm: bytes) -> None:
        self.ck, key = _hkdf(self.ck, ikm)
        self.cipher = CipherState(key)

    def encrypt_and_hash(self, plaintext: bytes) -> bytes:
        ciphertext = self.cipher.encrypt(self.h, plaintext)
        self.mix_hash(ciphertext)
        return ciphertext

    def decrypt_and_hash(self, ciphertext: bytes) -> bytes:
        plaintext = self.cipher.decrypt(self.h, ciphertext)
        self.mix_hash(ciphertext)
        return plaintext

    def split(self) -> tuple[CipherState, CipherState]:
        first, second = _hkdf(self.ck, b"")
        return CipherState(first), CipherState(second)


class Initiator:
    """Initiator of ``Noise_XX``: ``-> e`` / ``<- e, ee, s, es`` / ``-> s, se``.

    The calls run once each, in order: ``first_message``, ``read_second``,
    ``third_message``, ``finish``. Any other order, or any failure, ends the handshake.
    """

    def __init__(
        self,
        prologue: bytes = b"",
        *,
        ephemeral: X25519PrivateKey | None = None,
        static: X25519PrivateKey | None = None,
    ) -> None:
        self._e = ephemeral or X25519PrivateKey.generate()
        self._s = static or X25519PrivateKey.generate()
        self._state = SymmetricState(prologue)
        self._re = b""
        self._step = 0

    def __repr__(self) -> str:
        return f"Initiator(step={self._step})"

    def _advance(self, step: int) -> None:
        """Mark the handshake dead until the step succeeds; ``_done`` revives it."""
        if self._step != step:
            raise HandshakeError("handshake call out of order")
        self._step = -1

    def _done(self, step: int) -> None:
        self._step = step + 1

    def first_message(self, payload: bytes) -> bytes:
        self._advance(0)
        e = public_bytes(self._e)
        self._state.mix_hash(e)
        message = e + self._state.encrypt_and_hash(payload)
        self._done(0)
        return message

    def read_second(self, message: bytes) -> bytes:
        """Process ``e, ee, s, es`` and return the responder's decrypted payload."""
        self._advance(1)
        if len(message) < 2 * DHLEN + 2 * TAGLEN:
            raise HandshakeError("second handshake message is too short")
        self._re = message[:DHLEN]
        self._state.mix_hash(self._re)
        self._state.mix_key(dh(self._e, self._re))
        rs = self._state.decrypt_and_hash(message[DHLEN : 2 * DHLEN + TAGLEN])
        self._state.mix_key(dh(self._e, rs))
        payload = self._state.decrypt_and_hash(message[2 * DHLEN + TAGLEN :])
        self._done(1)
        return payload

    def third_message(self, payload: bytes = b"") -> bytes:
        self._advance(2)
        encrypted_static = self._state.encrypt_and_hash(public_bytes(self._s))
        self._state.mix_key(dh(self._s, self._re))
        message = encrypted_static + self._state.encrypt_and_hash(payload)
        self._done(2)
        return message

    def finish(self) -> tuple[CipherState, CipherState]:
        """Return ``(send, receive)`` transport cipher states."""
        self._advance(3)
        ciphers = self._state.split()
        self._done(3)
        return ciphers
