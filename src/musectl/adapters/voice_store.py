"""The voice catalog and the user's custom voices, one JSON file each in musectl's home."""

from __future__ import annotations

import json
import os
import secrets
from contextlib import suppress
from dataclasses import asdict, astuple
from datetime import datetime
from pathlib import Path

from musectl.domain.custom_voice import CustomVoice
from musectl.domain.problem import MuseProblem, invalid_input
from musectl.domain.voice import Voice, VoiceCatalog

_VERSION = 1


def _write(path: Path, data: dict[str, object]) -> None:
    """Replace ``path`` in one step with a private file, or leave it as it is."""
    text = json.dumps(data, ensure_ascii=False)
    temp = path.parent / f".{path.name}.{secrets.token_hex(8)}.tmp"
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp, path)
    finally:
        # A parent that is a file raises ENOTDIR here on POSIX, not FileNotFoundError.
        with suppress(OSError):
            temp.unlink(missing_ok=True)


class JsonVoiceStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> VoiceCatalog | None:
        """The saved catalog; ``None`` when there is none or it cannot be read, so it is read again."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data["version"] != _VERSION:
                return None
            voices = tuple(Voice(**entry) for entry in data["voices"])
            if not all(isinstance(f, str) for v in voices for f in astuple(v)):
                return None
            return VoiceCatalog(datetime.fromisoformat(data["fetched_at"]), voices)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save(self, catalog: VoiceCatalog) -> bool:
        """Whether the catalog was saved; a home that cannot be written keeps the old copy."""
        data: dict[str, object] = {
            "version": _VERSION,
            "fetched_at": catalog.fetched_at.isoformat(),
            "voices": [asdict(v) for v in catalog.voices],
        }
        try:
            _write(self.path, data)
            return True
        except OSError:
            return False


class JsonCustomVoiceStore:
    """The user's own data: a file that cannot be read is refused, never replaced."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> tuple[CustomVoice, ...]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data["version"] != _VERSION:
                raise ValueError
            return tuple(CustomVoice(**entry) for entry in data["voices"])
        except FileNotFoundError:
            return ()
        except (OSError, ValueError, KeyError, TypeError, MuseProblem):
            raise invalid_input.not_sent(
                f"{self.path.name} in the musectl home cannot be read; "
                "repair it or move it aside"
            ) from None

    def save(self, voices: tuple[CustomVoice, ...]) -> None:
        # shortcut: no lock, so of two saves at the same moment the last one wins;
        # take a FileLock if voices are ever saved by a program.
        self.load()
        try:
            _write(
                self.path,
                {"version": _VERSION, "voices": [asdict(v) for v in voices]},
            )
        except OSError as exc:
            raise invalid_input.not_sent(
                f"{self.path.name} in the musectl home could not be written "
                f"({exc.strerror or type(exc).__name__})"
            ) from None
