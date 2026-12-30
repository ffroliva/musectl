"""The per-user home holding the saved Muse session. It holds live cookies."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext, suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from musectl.adapters.dotenv_file import is_explicit, read_local
from musectl.adapters.lock import FileLock
from musectl.domain.problem import MuseProblem, busy, invalid_input, not_logged_in

# Sites whose cookies and origin storage the saved session keeps.
SESSION_DOMAINS: tuple[str, ...] = ("muse.ai",)

_DPAPI_PREFIX = b"MUSECTL-DPAPI\0"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_PROFILE_PREFIX = "musectl-profile-"
_UNREADABLE = "the saved session cannot be read"
NO_SESSION = "no saved Muse session"
# 0.2.0rc1 used "profile-" and the eight characters ``mkdtemp`` adds.
_OLD_PROFILE = re.compile(r"profile-[a-z0-9_]{8}")


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    """Protect or unprotect bytes for the current Windows user with DPAPI."""
    if sys.platform != "win32":
        raise OSError("Windows session protection is unavailable on this platform")
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.c_void_p)]

    source = ctypes.create_string_buffer(data, len(data))
    incoming = DataBlob(len(data), ctypes.cast(source, ctypes.c_void_p))
    outgoing = DataBlob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [
        ctypes.POINTER(DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DataBlob),
    ]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    ok = fn(
        ctypes.byref(incoming),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(outgoing),
    )
    if not ok:
        raise OSError("Windows session protection failed")
    try:
        return ctypes.string_at(outgoing.pbData, outgoing.cbData)
    finally:
        if outgoing.pbData:
            kernel32.LocalFree(outgoing.pbData)


def _protect(data: bytes) -> bytes:
    return _DPAPI_PREFIX + _dpapi(data, protect=True)


def _unprotect(data: bytes) -> bytes:
    return _dpapi(data, protect=False)


def _parse_state(raw: bytes) -> dict[str, Any]:
    try:
        state = json.loads(raw)
    except ValueError:
        raise not_logged_in.not_sent(_UNREADABLE) from None
    if not isinstance(state, dict):
        raise not_logged_in.not_sent(_UNREADABLE)
    cookies = state.get("cookies", [])
    origins = state.get("origins", [])
    if not isinstance(cookies, list) or not isinstance(origins, list):
        raise not_logged_in.not_sent(_UNREADABLE)
    return state


def _allowed(host: str, domains: tuple[str, ...]) -> bool:
    host = host.lower().lstrip(".")
    return any(host == d or host.endswith("." + d) for d in domains)


def cookie_header(cookies: Iterable[object], domain: str) -> str:
    """Format only valid cookies for the requested domain."""
    target = (domain.lower().lstrip("."),)
    pairs: list[str] = []
    for entry in cookies:
        if not isinstance(entry, dict):
            continue
        cookie_domain = entry.get("domain")
        name = entry.get("name")
        value = entry.get("value")
        if (
            not isinstance(cookie_domain, str)
            or not _allowed(cookie_domain, target)
            or not isinstance(name, str)
            or not name
            or not isinstance(value, str)
            or "\r" in name
            or "\n" in name
            or "\r" in value
            or "\n" in value
        ):
            continue
        pairs.append(f"{name}={value}")
    return "; ".join(pairs)


def keep_session_domains(
    state: dict[str, Any], domains: tuple[str, ...]
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Keep only cookies and origin storage of ``domains`` and their subdomains.

    Returns the filtered state and the cookie domain names kept and dropped.
    """
    cookies = state.get("cookies", [])
    keep = [c for c in cookies if _allowed(c.get("domain", ""), domains)]
    origins = [
        o
        for o in state.get("origins", [])
        if _allowed(urlsplit(o.get("origin", "")).hostname or "", domains)
    ]
    kept = {c.get("domain", "") for c in keep}
    dropped = {c.get("domain", "") for c in cookies} - kept
    return (
        {**state, "cookies": keep, "origins": origins},
        sorted(kept),
        sorted(dropped),
    )


def default_home() -> Path:
    """``$MUSECTL_HOME``, else ``MUSECTL_HOME`` in a named env file, else ``~/.musectl``.

    Never from ``./.env``: the working folder may be someone else's, and the home holds the session.
    """
    local = (
        read_local()
    )  # an unreadable file is reported even when it cannot set the home
    named = os.environ.get("MUSECTL_HOME") or (
        local.get("MUSECTL_HOME") if is_explicit() else None
    )
    return (
        Path(named).expanduser()
        if named and named.strip()
        else Path.home() / ".musectl"
    )


class SessionStore:
    def __init__(self, home: Path, *, root: Path | None = None) -> None:
        self.home = home
        self.root = root  # the musectl home holding this profile, made private first
        self.state_path = home / "session.json"  # Playwright storage state
        self.profile_dir = home / "profile"  # persistent profile of older releases
        self.lock_path = home / "generate.lock"
        self.login_lock_path = home / "login.lock"

    def exists(self) -> bool:
        return self.state_path.is_file()

    def cookie_header(self, domain: str = "muse.ai") -> str:
        """Build a ``Cookie`` header for ``domain`` and its subdomains from ``session.json``.

        Never logs cookie values. Raises ``not-logged-in`` (``NotSent``)
        when no saved session exists or the file cannot be read.
        """
        state = self.read()
        return cookie_header(state.get("cookies", []), domain)

    def read(self) -> dict[str, Any]:
        """Read storage state, upgrading a legacy plain file on Windows."""
        try:
            raw = self.state_path.read_bytes()
        except FileNotFoundError:
            raise not_logged_in.not_sent(NO_SESSION) from None
        except OSError:
            raise not_logged_in.not_sent(_UNREADABLE) from None
        if sys.platform == "win32":
            if raw.startswith(_DPAPI_PREFIX):
                try:
                    raw = _unprotect(raw.removeprefix(_DPAPI_PREFIX))
                except OSError:
                    raise not_logged_in.not_sent(_UNREADABLE) from None
                return _parse_state(raw)
            state = _parse_state(raw)
            self._migrate_plain(raw)
            return state
        return _parse_state(raw)

    def _migrate_plain(self, plain: bytes) -> None:
        with (
            suppress(MuseProblem, OSError),
            FileLock(self.login_lock_path, "another sign-in is running"),
        ):
            if self.state_path.read_bytes() == plain:
                self._write_bytes(_protect(plain))

    def _write_bytes(self, payload: bytes) -> None:
        fd, temporary = tempfile.mkstemp(
            dir=self.home, prefix="session-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
            os.chmod(temporary, 0o600)  # mkstemp's mode is reduced by the umask
            os.replace(temporary, self.state_path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def _make_home(self) -> None:
        try:
            for folder in (self.root, self.home) if self.root else (self.home,):
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.chmod(folder, 0o700)  # tightens a folder made looser earlier
        except OSError:
            # For example a home owned by another user; the path stays out of the detail.
            raise invalid_input(
                "the musectl home folder cannot be made private to this user; "
                "set MUSECTL_HOME to a folder this user owns"
            ) from None

    def _profiles(self) -> list[Path]:
        """The sign-in profiles still on disk.

        ``profile/`` and a ``profile-*`` folder of an earlier release count only with
        Chromium's ``Default/``, which holds the cookies; others are the user's.
        """
        old = [p for p in self.home.glob("profile-*") if _OLD_PROFILE.fullmatch(p.name)]
        new = [p for p in self.home.glob(f"{_PROFILE_PREFIX}*") if p.is_dir()]
        return new + [
            p for p in (self.profile_dir, *old) if os.path.isdir(p / "Default")
        ]

    @contextmanager
    def login_profile(self) -> Iterator[Path]:
        """A fresh browser profile for one sign-in, removed when it ends.

        Raises ``busy`` if another login runs or a profile stays on disk.
        """
        created = not self.home.exists()
        try:
            with self._login_profile() as profile:
                yield profile
        except BaseException:
            # An empty folder would count as a profile and stop commands that name none.
            if created and set(self.home.glob("*")) <= {self.login_lock_path}:
                with suppress(MuseProblem):
                    self.remove_home()
            raise

    @contextmanager
    def _login_profile(self) -> Iterator[Path]:
        self._make_home()
        # The lock keeps a running login's profile from being taken for a leftover.
        with FileLock(self.login_lock_path, "another sign-in is running"):
            for leftover in self._profiles():
                _remove_profile(leftover)
            profile = Path(tempfile.mkdtemp(dir=self.home, prefix=_PROFILE_PREFIX))
            try:
                yield profile
            except BaseException:
                # The login's own error wins; the next login removes the profile.
                with suppress(MuseProblem):
                    _remove_profile(profile, tries=20)
                raise
            # A closing browser can hold profile files for a moment on Windows.
            _remove_profile(profile, tries=20)

    def save(self, state: Any) -> None:
        """Write the storage state atomically, readable by this user only."""
        self._make_home()
        payload = json.dumps(state).encode("utf-8")
        self._write_bytes(_protect(payload) if sys.platform == "win32" else payload)
        # A new sign-in may be another account; the old name must not outlive it.
        with suppress(OSError):
            (self.home / "account").unlink(missing_ok=True)

    def delete(self) -> bool:
        """Remove the login profiles and session. False if there was no session.

        Raises ``busy`` if either stays on disk or a sign-in is running.
        """
        if not os.path.isdir(self.home):
            return False  # taking the lock would create it
        try:
            # A running sign-in would save its session after this reported success.
            with FileLock(self.login_lock_path, "a sign-in is running"):
                return self._delete()
        except OSError:  # the lock file itself cannot be opened
            raise busy("the saved session could not be removed") from None

    def remove_home(
        self, guard: Callable[[], AbstractContextManager[object]] = nullcontext
    ) -> None:
        """Remove the whole profile folder, the session first; nothing to do if it is gone.

        ``guard`` is the generation lock, held while the contents go. Raises ``busy`` if
        anything stays on disk or a sign-in or generation is running.
        """
        if not os.path.isdir(self.home):
            return
        locks = (self.login_lock_path, self.lock_path)
        try:
            with guard(), FileLock(self.login_lock_path, "a sign-in is running"):
                self._delete()
                for entry in self.home.iterdir():
                    if entry in locks:
                        continue
                    if entry.is_dir() and not entry.is_symlink():
                        shutil.rmtree(entry, onexc=_ignore_missing)
                    else:
                        entry.unlink(missing_ok=True)
            # Windows cannot delete an open file, so the locks go after their release.
            # shortcut: on POSIX a process that locks one in between is not excluded;
            # keep the locks outside the folder if that is ever seen.
            for lock in locks:
                lock.unlink(missing_ok=True)
            self.home.rmdir()
        except OSError:
            raise busy(
                "the profile folder could not be removed; close other musectl "
                "processes and run `musectl auth logout` again"
            ) from None

    def _delete(self) -> bool:
        # Profiles first: if one is held, the session stays and a retry still finds it.
        # A login that was killed before it cleaned up leaves its profile.
        for profile in self._profiles():
            _remove_profile(profile)
        # A save killed mid-write leaves its temp file, cookies and all.
        try:
            for leftover in self.home.glob("session-*.tmp"):
                leftover.unlink(missing_ok=True)
        except OSError:
            raise busy("a partial session file could not be removed") from None
        try:
            self.state_path.unlink()
        except FileNotFoundError:
            return False
        except OSError:
            raise busy("the saved session could not be removed") from None
        return True


def _remove_profile(path: Path, tries: int = 1) -> None:
    for attempt in range(tries):
        try:
            shutil.rmtree(path, onexc=_ignore_missing)
            return
        except OSError:
            if attempt + 1 < tries:
                time.sleep(0.1)
    raise busy("the login profile could not be removed; close its browser")


def _ignore_missing(function: object, path: str, error: BaseException) -> None:
    """``rmtree`` hook: an entry that is already gone is not a failure."""
    if not isinstance(error, FileNotFoundError):
        raise error
