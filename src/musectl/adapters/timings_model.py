"""Install the pinned faster-whisper model with size and digest checks."""

from __future__ import annotations

import hashlib
import os
import tempfile
from http.client import HTTPException
from pathlib import Path
from urllib.request import urlopen

from musectl.domain.problem import timings_model_download

REPOSITORY = "Systran/faster-whisper-base"
REVISION = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
FILES = {
    "config.json": (
        2309,
        "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a",
    ),
    "model.bin": (
        145217532,
        "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
    ),
    "tokenizer.json": (
        2203239,
        "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    ),
    "vocabulary.txt": (
        459861,
        "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    ),
}


def incomplete(target: Path) -> list[str]:
    """Pinned files that are missing or not their pinned size; reads no content."""
    return [
        name
        for name, (size, _) in FILES.items()
        if not (target / name).is_file() or (target / name).stat().st_size != size
    ]


def bytes_to_download(target: Path) -> int:
    """Size of the files ``install`` would fetch: absent or failing their digest."""
    return sum(
        size
        for name, (size, digest) in FILES.items()
        if not _valid(target / name, size, digest)
    )


def install(target: Path, base_url: str = "https://huggingface.co") -> None:
    target.mkdir(parents=True, exist_ok=True)
    for name, (size, digest) in FILES.items():
        destination = target / name
        if _valid(destination, size, digest):
            continue
        destination.unlink(missing_ok=True)
        url = f"{base_url}/{REPOSITORY}/resolve/{REVISION}/{name}"
        try:
            _fetch(url, destination, size, digest)
        except (OSError, ValueError, HTTPException) as exc:
            raise timings_model_download(
                f"timings model download failed for {name}: {type(exc).__name__}"
            ) from None


def _fetch(url: str, destination: Path, size: int, digest: str) -> None:
    fd, temporary = tempfile.mkstemp(
        prefix=f".{destination.name}.", dir=destination.parent
    )
    try:
        count, hasher = 0, hashlib.sha256()
        with (
            os.fdopen(fd, "wb") as output,
            urlopen(url, timeout=60) as response,  # noqa: S310 - pinned HTTPS source
        ):
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > size:
                    raise ValueError("model file exceeds pinned size")
                hasher.update(chunk)
                output.write(chunk)
        if count != size or hasher.hexdigest() != digest:
            raise ValueError("model file failed pinned size or SHA-256 check")
        os.replace(temporary, destination)
    finally:  # also on Ctrl+C: a part of this size must not stay
        Path(temporary).unlink(missing_ok=True)


def _valid(path: Path, size: int, digest: str) -> bool:
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest
