"""Pure domain types for Muse library items, media references and workspace paths."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import ClassVar, NoReturn
from urllib.parse import quote, urlsplit

from musectl.domain.problem import invalid_input

_MAX_PATH_BYTES = 1024
_MAX_SEGMENT_BYTES = 255
_HTTPS_PORT = 443
_REPEATED_SLASH = re.compile(r"/+")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


@dataclass(frozen=True)
class WorkspacePath:
    """Validated relative path inside a Muse workspace."""

    text: str
    ROOT: ClassVar[WorkspacePath]

    @classmethod
    def parse(cls, text: str) -> WorkspacePath:
        """Normalise separators and validate ``text`` as a non-root workspace path."""
        normalised = (
            _REPEATED_SLASH.sub("/", text.replace("\\", "/"))
            .removeprefix("/")
            .rstrip("/")
        )
        if not normalised:
            raise invalid_input(
                "workspace path must not be empty; use WorkspacePath.ROOT for the root"
            )
        if _CONTROL_CHARS.search(normalised):
            raise invalid_input("workspace path must not contain control characters")
        if "?" in normalised or "#" in normalised:
            raise invalid_input("workspace path must not contain '?' or '#'")
        if _URL_SCHEME.match(normalised):
            raise invalid_input(
                "workspace path must not start with a URL scheme or drive prefix"
            )
        if len(normalised.encode("utf-8")) > _MAX_PATH_BYTES:
            raise invalid_input("workspace path exceeds 1024 UTF-8 bytes")
        for segment in normalised.split("/"):
            if segment in (".", ".."):
                raise invalid_input(
                    "workspace path must not contain '.' or '..' segments"
                )
            if len(segment.encode("utf-8")) > _MAX_SEGMENT_BYTES:
                raise invalid_input("workspace path segment exceeds 255 UTF-8 bytes")
        return cls(normalised)

    def url_path(self) -> str:
        """Return the path with each segment percent-encoded and joined by ``/``."""
        if not self.text:
            return ""
        return "/".join(quote(segment, safe="") for segment in self.text.split("/"))

    @property
    def name(self) -> str:
        """Return the final path segment, or an empty string for ``ROOT``."""
        return self.text.rsplit("/", 1)[-1]

    @property
    def parent(self) -> WorkspacePath:
        """Return the parent directory, raising ``ValueError`` for ``ROOT``."""
        if not self.text:
            raise ValueError("WorkspacePath.ROOT has no parent")
        head, sep, _ = self.text.rpartition("/")
        return WorkspacePath(head) if sep else self.ROOT

    def child(self, name: str) -> WorkspacePath:
        """Return a validated child path one segment below this path."""
        if not name or "/" in name or "\\" in name:
            raise invalid_input(
                "workspace path child must be a single non-empty segment"
            )
        combined = f"{self.text}/{name}" if self.text else name
        return WorkspacePath.parse(combined)


WorkspacePath.ROOT = WorkspacePath("")


class LibraryView(StrEnum):
    IMAGES = "images"
    VIDEOS = "videos"
    AUDIO = "audio"
    DOCUMENTS = "documents"
    SPACES = "spaces"
    PODCASTS = "podcasts"
    FILES = "files"


class EntryKind(StrEnum):
    FILE = "file"
    FOLDER = "folder"
    OTHER = "other"

    @classmethod
    def from_wire(cls, value: str) -> EntryKind:
        """Map a wire entry kind string to an ``EntryKind`` member."""
        return _WIRE_ENTRY_KINDS.get(value.lower(), cls.OTHER)


_WIRE_ENTRY_KINDS: dict[str, EntryKind] = {
    "file": EntryKind.FILE,
    "dir": EntryKind.FOLDER,
    "directory": EntryKind.FOLDER,
    "folder": EntryKind.FOLDER,
}


@dataclass(frozen=True)
class WorkspaceEntry:
    """One file or directory entry returned from a workspace listing."""

    path: WorkspacePath
    kind: EntryKind
    size: int | None
    modified_at: datetime | None
    read_only: bool = False


@dataclass(frozen=True)
class WorkspaceFile:
    """Reference to a file located at a validated ``WorkspacePath``."""

    path: WorkspacePath


@dataclass(frozen=True, init=False)
class SignedUrl:
    """Validated HTTPS URL whose query string is omitted from string representations."""

    url: str
    __match_args__ = ("url",)

    def __init__(self, *_args: object, **_kwargs: object) -> NoReturn:
        raise TypeError("use SignedUrl.parse() to construct SignedUrl")

    @classmethod
    def parse(cls, url: str, allowed_hosts: frozenset[str]) -> SignedUrl:
        """Validate ``url`` as HTTPS against ``allowed_hosts``."""
        if _CONTROL_CHARS.search(url):
            raise invalid_input("signed URL must not contain control characters")
        parsed = urlsplit(url)
        if parsed.scheme != "https":
            raise invalid_input("signed URL must use the https scheme")
        if parsed.username is not None or parsed.password is not None:
            raise invalid_input("signed URL must not contain userinfo")
        try:
            port = parsed.port
        except ValueError:
            raise invalid_input("signed URL has an invalid port") from None
        if port is not None and port != _HTTPS_PORT:
            raise invalid_input("signed URL port must be 443 when specified")
        host = parsed.hostname
        allowed = {h.lower() for h in allowed_hosts}
        if not host or host not in allowed:
            raise invalid_input("signed URL host is not allowed")
        instance = object.__new__(cls)
        object.__setattr__(instance, "url", url)
        return instance

    def display(self) -> str:
        """Return scheme, host and path only, omitting query and fragment."""
        parsed = urlsplit(self.url)
        return f"{parsed.scheme}://{parsed.hostname}{parsed.path}"

    def __str__(self) -> str:
        return self.display()

    def __repr__(self) -> str:
        return f"SignedUrl({self.display()!r})"


MediaRef = WorkspaceFile | SignedUrl


@dataclass(frozen=True)
class LibraryItem:
    """One item in a Muse library view."""

    id: str
    view: LibraryView
    title: str | None
    created_at: datetime | None
    size: int | None
    mime_type: str | None
    ref: MediaRef | None
    conversation_id: str | None = None


@dataclass(frozen=True)
class LibraryPage:
    """One page of library items with the paging markers of the reply."""

    items: tuple[LibraryItem, ...]
    has_more: bool
    total: int
    raw_count: int


def millis_to_datetime(ms: int | None) -> datetime | None:
    """Convert epoch milliseconds to a UTC ``datetime``, or ``None`` if absent or negative.

    Raises ``ValueError`` when the instant is outside the representable range.
    """
    if ms is None or ms < 0:
        return None
    seconds, millis = divmod(ms, 1000)
    try:
        return datetime.fromtimestamp(seconds, tz=UTC).replace(
            microsecond=millis * 1000
        )
    except (OverflowError, OSError) as error:
        raise ValueError("timestamp out of range") from error
