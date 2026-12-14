"""Test-only Noise XX responder, the counterpart of the initiator in ``musectl.adapters.noise``."""

from __future__ import annotations

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from musectl.adapters.noise.crypto import (
    DHLEN,
    TAGLEN,
    CipherState,
    HandshakeError,
    SymmetricState,
    dh,
    public_bytes,
)


class Responder:
    """Responder role of ``Noise_XX_25519_AESGCM_SHA256``: ``<- e`` / ``-> e, ee, s, es`` / ``<- s, se``."""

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

    def _advance(self, step: int) -> None:
        if self._step != step:
            raise HandshakeError("handshake call out of order")
        self._step += 1

    def read_first(self, message: bytes) -> bytes:
        self._advance(0)
        self._re = message[:DHLEN]
        self._state.mix_hash(self._re)
        return self._state.decrypt_and_hash(message[DHLEN:])

    def second_message(self, payload: bytes) -> bytes:
        self._advance(1)
        e = public_bytes(self._e)
        self._state.mix_hash(e)
        self._state.mix_key(dh(self._e, self._re))
        encrypted_static = self._state.encrypt_and_hash(public_bytes(self._s))
        self._state.mix_key(dh(self._s, self._re))
        return e + encrypted_static + self._state.encrypt_and_hash(payload)

    def read_third(self, message: bytes) -> bytes:
        self._advance(2)
        rs = self._state.decrypt_and_hash(message[: DHLEN + TAGLEN])
        self._state.mix_key(dh(self._e, rs))
        return self._state.decrypt_and_hash(message[DHLEN + TAGLEN :])

    def finish(self) -> tuple[CipherState, CipherState]:
        """Return ``(send, receive)``; the responder sends with the second Split() output."""
        self._advance(3)
        first, second = self._state.split()
        return second, first
