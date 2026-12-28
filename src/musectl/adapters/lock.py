"""One generation at a time: an OS handle lock, so a crash leaves nothing stale."""

from __future__ import annotations

import errno
import importlib
import os
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import IO, Self

from musectl.domain.problem import busy

# A module flag, not ``os.name`` inline, so tests run either branch on either OS.
_WINDOWS = os.name == "nt"
# msvcrt and fcntl go through import_module: pyright cannot narrow on that flag.


class FileLock:
    """Context manager; entering raises the ``busy`` problem if the lock is held."""

    def __init__(
        self,
        path: Path,
        detail: str = "another generation is running",
        *,
        make_folder: bool = True,
    ) -> None:
        self.path = path
        self.make_folder = make_folder
        self.detail = detail  # the ``busy`` detail when the lock is held
        self._file: IO[bytes] | None = None

    def __enter__(self) -> Self:
        if self.make_folder:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        # The errnos that mean another holder; anything else is a real failure.
        held = (
            {errno.EACCES, errno.EDEADLK}
            if _WINDOWS
            else {errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES}
        )
        try:
            if _WINDOWS:
                msvcrt = importlib.import_module("msvcrt")

                handle.seek(0)
                if handle.read(1) == b"":
                    handle.write(b"\0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl = importlib.import_module("fcntl")

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            handle.close()
            if error.errno in held:
                raise busy(self.detail) from None
            raise
        self._file = handle
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._file is None:
            return
        # Closing the handle releases the lock anyway; a raise here would lose
        # a result that is already paid for.
        try:
            with suppress(OSError):
                self._unlock(self._file)
        finally:
            self._file.close()
            self._file = None

    @staticmethod
    def _unlock(handle: IO[bytes]) -> None:
        if _WINDOWS:
            msvcrt = importlib.import_module("msvcrt")

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl = importlib.import_module("fcntl")

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
