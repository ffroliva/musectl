"""Selection of media by type and file extension."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from musectl.domain.problem import invalid_input

IMAGE = "image"
VIDEO = "video"
AUDIO = "audio"
DOCUMENT = "document"
TYPES = (IMAGE, VIDEO, AUDIO, DOCUMENT)

EXTENSION = re.compile(r"[a-z0-9]{1,8}", re.ASCII)
_DOCUMENT_EXTS = frozenset(
    {"pdf", "md", "txt", "docx", "doc", "odt", "rtf", "csv", "html"}
)
# Library audio entries carry neither a media kind nor a MIME type.
_EXT_TYPES = {
    **dict.fromkeys(("png", "jpg", "jpeg", "webp", "gif", "heic"), IMAGE),
    **dict.fromkeys(("mp4", "mov", "webm", "mkv"), VIDEO),
    **dict.fromkeys(("mp3", "wav", "m4a", "ogg", "aac", "flac", "opus"), AUDIO),
    **dict.fromkeys(_DOCUMENT_EXTS, DOCUMENT),
}
MEDIA_TYPES = frozenset({IMAGE, VIDEO, AUDIO})
MEDIA_EXTENSIONS = frozenset(
    ext for ext, kind in _EXT_TYPES.items() if kind in MEDIA_TYPES
)


def extension_of(name: str) -> str:
    """Return the lower-cased extension of the last segment of ``name``, or ``""``."""
    return PurePosixPath(name.replace("\\", "/")).suffix.lower().removeprefix(".")


def media_type(name: str, kind: str | None, mime: str | None) -> str | None:
    """Classify an item as one of ``TYPES``, or ``None`` when nothing tells."""
    if kind in MEDIA_TYPES:
        return kind
    major = (mime or "").partition("/")[0].lower()
    if major in MEDIA_TYPES:
        return major
    if mime and _is_document_mime(mime.lower()):
        return DOCUMENT
    return _EXT_TYPES.get(extension_of(name))


def _is_document_mime(mime: str) -> bool:
    return (
        mime == "application/pdf"
        or mime.startswith("text/")
        or "officedocument" in mime
        or "opendocument" in mime
    )


@dataclass(frozen=True)
class MediaFilter:
    """Types and extensions to keep; an empty set keeps everything."""

    types: frozenset[str] = frozenset()
    exts: frozenset[str] = frozenset()

    @classmethod
    def parse(cls, types: Sequence[str], exts: Sequence[str]) -> MediaFilter:
        """Validate ``--type`` and ``--ext`` values."""
        unknown = [t for t in types if t not in TYPES]
        if unknown:
            raise invalid_input(f"--type must be one of {', '.join(TYPES)}")
        cleaned = {ext.lower().removeprefix(".") for ext in exts}
        if any(not EXTENSION.fullmatch(ext) for ext in cleaned):
            raise invalid_input("--ext must be 1 to 8 letters or digits, such as png")
        return cls(frozenset(types), frozenset(cleaned))

    def matches(self, name: str, kind: str | None, mime: str | None) -> bool:
        """Whether an item called ``name`` passes both the type and extension tests."""
        if self.exts and extension_of(name) not in self.exts:
            return False
        return not self.types or media_type(name, kind, mime) in self.types
