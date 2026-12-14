"""Read a ``.env`` file and edit one key in it, atomically and owner-only.

A small reader and writer in the standard library: ``KEY=value`` lines, ``#`` comments,
single or double quotes, no expansion. Every line that is not the edited key keeps its exact
bytes. shortcut: a quoted value cannot span lines; upgrade if a setting ever needs that.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
from pathlib import Path

from musectl.domain.problem import MuseProblem, invalid_input

_LINE = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*=(.*)", re.DOTALL)
_LINES = re.compile(r"[^\r\n]+(?:\r\n|\r|\n)?|\r\n|\r|\n")
_BARE = re.compile(r"[A-Za-z0-9_./:@,+=%-]+")


def quote(value: str) -> str:
    """``value`` as the text of a dotenv value that ``read`` returns unchanged."""
    if any(char in value for char in "\r\n\0"):
        raise ValueError("a .env value cannot contain CR, LF or NUL")
    if "${" in value:
        raise ValueError("a .env value cannot contain a ${NAME} reference")
    if _BARE.fullmatch(value):
        return value
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _value(text: str) -> str:
    text = text.strip()
    if text[:1] in ("'", '"'):
        mark, out, escaped = text[0], [], False
        for char in text[1:]:
            if escaped:
                out.append(char if char in (mark, "\\") else "\\" + char)
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == mark:
                return "".join(out)
            else:
                out.append(char)
        return text  # unterminated: keep it as written
    return re.split(r"\s#", text, maxsplit=1)[0].strip()


def _parse(line: str) -> tuple[str, str] | None:
    match = (
        None if line.strip().startswith("#") else _LINE.fullmatch(line.rstrip("\r\n"))
    )
    return (match[1].upper(), _value(match[2])) if match else None


def _read_text(path: Path) -> str | None:
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        # The position only: the offending bytes may belong to a secret.
        raise invalid_input(
            f"{path} is not valid UTF-8 (byte offset {exc.start}); "
            "make it a readable text file or move it aside"
        ) from None
    except OSError as exc:
        raise invalid_input(
            f"{path} cannot be read ({exc.strerror or type(exc).__name__})"
        ) from None


def read(path: Path) -> dict[str, str]:
    """The file's settings by upper-case key, the last line winning; ``{}`` if absent."""
    found: dict[str, str] = {}
    for line in _LINES.findall(_read_text(path) or ""):
        if (pair := _parse(line)) is not None:
            found[pair[0]] = pair[1]
    return found


_explicit: str | None = None


def use(path: str | None) -> None:
    """Name the file that takes the place of ``./.env`` for this run (``--env-file``)."""
    global _explicit
    _explicit = path


def is_explicit() -> bool:
    return bool(_explicit or os.environ.get("MUSECTL_ENV_FILE"))


def local_path() -> Path:
    """``--env-file``, else ``$MUSECTL_ENV_FILE``, else ``./.env``."""
    return Path(_explicit or os.environ.get("MUSECTL_ENV_FILE") or Path.cwd() / ".env")


def read_local() -> dict[str, str]:
    """The local file's settings; a named file must exist, the default one need not."""
    path = local_path()
    if not path.is_file():
        if is_explicit():
            raise invalid_input(f"the env file {path} does not exist or is not a file")
        return {}  # e.g. a virtualenv named .env
    return read(path)


def _refusal(path: Path, reason: str) -> MuseProblem:
    return invalid_input(f"{path} {reason}")


def write(path: Path, key: str, value: str | None) -> bool:
    """Set ``key`` to ``value`` (removed if ``None``), keeping every other line.

    The first line of the key is replaced in place and the others dropped; a new key is
    appended with the file's dominant line ending. Returns ``False``, writing nothing, when
    there is nothing to remove. ``ValueError`` if ``value`` cannot be written.
    """
    new = None if value is None else f"{key}={quote(value)}"
    if path.is_symlink():
        raise _refusal(path, "is a symbolic link, which is never followed")
    if (
        sys.platform != "win32" and path.exists() and path.stat().st_uid != os.getuid()
    ):  # pragma: no cover
        raise _refusal(path, "is owned by another user")
    text = _read_text(path) or ""
    kept, matched = _substitute(text, key.upper(), new)
    if new is None and not matched:
        return False
    if new is not None and not matched:
        kept = _append(kept, new, _dominant_ending(text))
    _replace(path, "".join(kept))
    return True


def _substitute(text: str, key: str, new: str | None) -> tuple[list[str], bool]:
    """The lines of ``text`` with the first ``key`` line replaced and the others dropped."""
    kept: list[str] = []
    matched = False
    for line in _LINES.findall(text):
        pair = _parse(line)
        if pair is None or pair[0] != key:
            kept.append(line)
            continue
        if new is not None and not matched:
            kept.append(new + line[len(line.rstrip("\r\n")) :])
        matched = True
    return kept, matched


def _dominant_ending(text: str) -> str:
    crlf = text.count("\r\n")
    return "\r\n" if crlf > text.count("\n") - crlf else "\n"


def _append(kept: list[str], new: str, ending: str) -> list[str]:
    if kept and not kept[-1].endswith(("\n", "\r")):
        kept[-1] += ending
    return [*kept, new + ending]


def _replace(path: Path, text: str) -> None:
    temp = path.parent / f".{path.name}.{secrets.token_hex(8)}.tmp"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(temp, path)
    except OSError as exc:
        raise _refusal(
            path, f"could not be written ({exc.strerror or type(exc).__name__})"
        ) from None
    finally:
        temp.unlink(missing_ok=True)
