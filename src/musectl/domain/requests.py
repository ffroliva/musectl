"""Validated image and video generation requests."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from musectl.domain.conversation import ChatChoice, ChatTarget
from musectl.domain.media import MediaKind, Turn
from musectl.domain.problem import invalid_input
from musectl.domain.script import has_html_entity

Mode = Literal["text", "edit", "animate", "reference"]

ASPECTS = {
    MediaKind.IMAGE: ("16:9", "9:16", "1:1"),
    MediaKind.VIDEO: ("16:9", "9:16"),
}
_DEADLINE_S = {MediaKind.IMAGE: 600.0, MediaKind.VIDEO: 1200.0}
_MODES = {
    MediaKind.IMAGE: ("text", "edit"),
    MediaKind.VIDEO: ("text", "animate", "reference"),
}
HEAD_BYTES = 12  # enough to tell the accepted formats apart
# A markdown link. The chat may show it differently than typed, and the run would
# then not find its own message after the quota is spent.
_MARKDOWN_LINK = re.compile(r"\[[^\[\]]*\]\(")


def has_chat_altered_text(text: str) -> bool:
    """Whether ``text`` holds a markdown link or HTML entity the chat may alter."""
    return bool(_MARKDOWN_LINK.search(text)) or has_html_entity(text)


def is_image(head: bytes) -> bool:
    """Whether these first bytes start a PNG, JPEG or WebP file."""
    return (
        head.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
        or head[:4] + head[8:HEAD_BYTES] == b"RIFFWEBP"
    )


@dataclass(frozen=True)
class ImageFile:
    """An input image and its first bytes; ``head`` is None if it could not be read."""

    path: Path
    head: bytes | None


@dataclass(frozen=True)
class MediaRequest:
    kind: MediaKind
    prompt: str
    mode: Mode
    aspect: str | None = None
    files: tuple[ImageFile, ...] = ()

    def __post_init__(self) -> None:
        errors: list[str] = []
        if self.mode not in _MODES.get(self.kind, ()):
            errors.append(f"{self.kind} cannot {self.mode}")
        errors.extend(self._prompt_errors())
        if self.aspect is not None and self.aspect not in ASPECTS.get(self.kind, ()):
            errors.append(f"unsupported aspect ratio for {self.kind}: {self.aspect}")
        if count_error := self._file_count_error():
            errors.append(count_error)
        errors.extend(filter(None, map(_file_error, self.files)))
        if errors:
            raise invalid_input("; ".join(errors))

    def _prompt_errors(self) -> list[str]:
        errors: list[str] = []
        if self.mode != "animate" and not self.prompt.strip():
            errors.append("prompt is empty")
        if has_chat_altered_text(self.prompt):
            errors.append(
                "prompt has a markdown link or an HTML entity: write it as plain text"
            )
        return errors

    def _file_count_error(self) -> str | None:
        if self.mode == "text":
            return "text mode takes no image file" if self.files else None
        if self.mode == "animate":
            return (
                "animate takes exactly one image file" if len(self.files) != 1 else None
            )
        return f"{self.mode} takes at least one image file" if not self.files else None

    def turn(self, chat: ChatTarget = ChatChoice.MAIN) -> Turn:
        paths = tuple(file.path for file in self.files)
        return Turn(self._wording(), self.kind, _DEADLINE_S[self.kind], paths, chat)

    def _wording(self) -> str:
        aspect = f", aspect ratio {self.aspect}" if self.aspect else ""
        match self.mode:
            case "edit":
                head = f"Edit the attached image into a new image{aspect}"
            case "animate":
                head = (
                    f"Animate the attached image into a video{aspect}, "
                    "using it as the first frame"
                )
            case "reference":
                head = (
                    f"Generate a video{aspect}, using the attached images as "
                    "references (not as the first frame)"
                )
            case _:
                noun = "an image" if self.kind is MediaKind.IMAGE else "a video"
                head = f"Generate {noun}{aspect}"
        return f"{head}: {self.prompt}" if self.prompt.strip() else head


def _file_error(file: ImageFile) -> str | None:
    if file.head is None:
        return f"cannot read image file: {file.path}"
    if is_image(file.head):
        return None
    return f"not a PNG, JPEG or WebP image: {file.path}"
