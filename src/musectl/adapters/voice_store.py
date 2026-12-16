"""The voice catalog saved as one JSON file in musectl's home."""

from __future__ import annotations

import json
import os
import secrets
from contextlib import suppress
from dataclasses import asdict, astuple
from datetime import datetime
from pathlib import Path

from musectl.domain.voice import Voice, VoiceCatalog

_VERSION = 1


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
        text = json.dumps(
            {
                "version": _VERSION,
                "fetched_at": catalog.fetched_at.isoformat(),
                "voices": [asdict(v) for v in catalog.voices],
            },
            ensure_ascii=False,
        )
        temp = self.path.parent / f".{self.path.name}.{secrets.token_hex(8)}.tmp"
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(temp, self.path)
            return True
        except OSError:
            return False
        finally:
            # A parent that is a file raises ENOTDIR here on POSIX, not FileNotFoundError.
            with suppress(OSError):
                temp.unlink(missing_ok=True)
