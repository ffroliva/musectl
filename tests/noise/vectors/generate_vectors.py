"""Generate the Noise_XX_25519_AESGCM_SHA256 test vectors with an independent implementation.

The vectors come from the ``noiseprotocol`` package (MIT License), used as a test-only tool
and never added to the project. Run from the repository root:

    uv run --no-project --with noiseprotocol==0.3.1 python tests/noise/vectors/generate_vectors.py
"""

from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path

from noise.connection import Keypair, NoiseConnection  # pyright: ignore[reportMissingImports]

NAME = b"Noise_XX_25519_AESGCM_SHA256"
COMMAND = (
    "uv run --no-project --with noiseprotocol==0.3.1 "
    "python tests/noise/vectors/generate_vectors.py"
)
OUT = Path(__file__).with_name("noise_xx_25519_aesgcm_sha256.json")


def _key(seed: int) -> bytes:
    return bytes((seed + i) % 256 for i in range(32))


def _party(
    initiator: bool, prologue: bytes, ephemeral: bytes, static: bytes
) -> NoiseConnection:
    conn = NoiseConnection.from_name(NAME)
    if initiator:
        conn.set_as_initiator()
    else:
        conn.set_as_responder()
    conn.set_prologue(prologue)
    conn.set_keypair_from_private_bytes(Keypair.STATIC, static)
    conn.set_keypair_from_private_bytes(Keypair.EPHEMERAL, ephemeral)
    conn.start_handshake()
    return conn


def _vector(
    name: str, prologue: bytes, seeds: tuple[int, int, int, int]
) -> dict[str, object]:
    ie, is_, re, rs = (_key(s) for s in seeds)
    init = _party(True, prologue, ie, is_)
    resp = _party(False, prologue, re, rs)
    payloads = [b"\x0a\x20" + _key(0x40), bytes(range(70)), b""]
    messages = []
    for index, payload in enumerate(payloads):
        sender, receiver = (init, resp) if index % 2 == 0 else (resp, init)
        ciphertext = sender.write_message(payload)
        assert receiver.read_message(ciphertext) == payload
        messages.append({"payload": payload.hex(), "ciphertext": ciphertext.hex()})
    assert init.handshake_finished
    assert resp.handshake_finished
    transport: dict[str, list[dict[str, str]]] = {
        "initiator_to_responder": [],
        "responder_to_initiator": [],
    }
    for index in range(3):
        for direction, sender, receiver in (
            ("initiator_to_responder", init, resp),
            ("responder_to_initiator", resp, init),
        ):
            payload = f"{direction} {index}".encode()
            ciphertext = sender.encrypt(payload)
            assert receiver.decrypt(ciphertext) == payload
            transport[direction].append(
                {"payload": payload.hex(), "ciphertext": ciphertext.hex()}
            )
    return {
        "name": name,
        "prologue": prologue.hex(),
        "initiator_ephemeral": ie.hex(),
        "initiator_static": is_.hex(),
        "responder_ephemeral": re.hex(),
        "responder_static": rs.hex(),
        "handshake": messages,
        "transport": transport,
    }


def main() -> None:
    version = importlib.metadata.version("noiseprotocol")
    document = {
        "_source": {
            "tool": "noiseprotocol",
            "version": version,
            "licence": "MIT",
            "command": COMMAND,
        },
        "protocol_name": NAME.decode(),
        "vectors": [
            _vector(
                "with prologue",
                b"musectl noise test prologue",
                (0x01, 0x21, 0x81, 0xA1),
            ),
            _vector("empty prologue", b"", (0x11, 0x31, 0x91, 0xB1)),
        ],
    }
    OUT.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
