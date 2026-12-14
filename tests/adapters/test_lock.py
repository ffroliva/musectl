import errno
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import musectl.adapters.lock as lock_module
from musectl.adapters.lock import FileLock
from musectl.domain.problem import MuseProblem


def test_lock_is_exclusive_and_released_after_exit(tmp_path):
    path = tmp_path / "nested" / "generate.lock"
    first = FileLock(path)

    with first:
        with pytest.raises(MuseProblem) as exc, FileLock(path):
            pass
        assert exc.value.problem.exit_code == 11

    with FileLock(path):
        pass


def test_lock_releases_when_body_raises(tmp_path):
    path = tmp_path / "generate.lock"

    with pytest.raises(ValueError), FileLock(path):
        raise ValueError("body failed")

    with FileLock(path):
        pass


def test_posix_lock_uses_flock(tmp_path, monkeypatch):
    calls = []
    flock = SimpleNamespace(
        LOCK_EX=1,
        LOCK_NB=2,
        LOCK_UN=4,
        flock=lambda fd, operation: calls.append(operation),
    )
    monkeypatch.setitem(sys.modules, "fcntl", flock)
    monkeypatch.setattr(lock_module, "_WINDOWS", False)

    with FileLock(tmp_path / "generate.lock"):
        pass

    assert calls == [flock.LOCK_EX | flock.LOCK_NB, flock.LOCK_UN]


def _fake_msvcrt(monkeypatch, locking):
    fake = SimpleNamespace(LK_NBLCK=1, LK_UNLCK=2, locking=locking)
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    monkeypatch.setattr(lock_module, "_WINDOWS", True)


def test_windows_branch_runs_on_any_os(tmp_path, monkeypatch):
    calls = []
    _fake_msvcrt(monkeypatch, lambda fd, mode, size: calls.append(mode))

    with FileLock(tmp_path / "generate.lock"):
        pass

    assert calls == [1, 2]


def _raising(code):
    def fail(*args):
        raise OSError(code, "lock failed")

    return fail


def _fake_fcntl(monkeypatch, flock):
    fake = SimpleNamespace(LOCK_EX=1, LOCK_NB=2, LOCK_UN=4, flock=flock)
    monkeypatch.setitem(sys.modules, "fcntl", fake)
    monkeypatch.setattr(lock_module, "_WINDOWS", False)


BRANCHES = [_fake_msvcrt, _fake_fcntl]


@pytest.mark.parametrize(
    ("fake", "code"),
    [
        (_fake_msvcrt, errno.EACCES),
        (_fake_msvcrt, errno.EDEADLK),
        (_fake_fcntl, errno.EAGAIN),
        (_fake_fcntl, errno.EWOULDBLOCK),
        (_fake_fcntl, errno.EACCES),
    ],
)
def test_contention_is_reported_as_busy(tmp_path, monkeypatch, fake, code):
    fake(monkeypatch, _raising(code))

    with pytest.raises(MuseProblem) as exc, FileLock(tmp_path / "generate.lock"):
        pass

    assert exc.value.problem.exit_code == 11


@pytest.mark.parametrize("fake", BRANCHES)
def test_other_lock_errors_pass_through_and_close_the_handle(
    tmp_path, monkeypatch, fake
):
    fake(monkeypatch, _raising(errno.EIO))
    opened = []
    real = Path.open

    def spy(self, *args, **kwargs):
        opened.append(real(self, *args, **kwargs))
        return opened[-1]

    monkeypatch.setattr(Path, "open", spy)

    with pytest.raises(OSError) as exc, FileLock(tmp_path / "generate.lock"):
        pass

    assert exc.value.errno == errno.EIO
    assert [handle.closed for handle in opened] == [True]


@pytest.mark.parametrize("fake", BRANCHES)
def test_a_failed_unlock_is_suppressed_and_closes_the_handle(
    tmp_path, monkeypatch, fake
):
    unlocking = []

    def lock_then_fail(*args):
        if unlocking:
            raise OSError(errno.EIO, "unlock failed")

    fake(monkeypatch, lock_then_fail)
    lock = FileLock(tmp_path / "generate.lock")

    handle = None

    # Closing the handle releases the lock; a raise would lose a paid result.
    with lock:
        handle = lock._file
        unlocking.append(True)

    assert handle is not None
    assert handle.closed


def test_lock_creates_its_directory_for_the_user_only(tmp_path, monkeypatch):
    modes = []
    real = Path.mkdir

    def spy(self, mode=0o777, parents=False, exist_ok=False):
        modes.append(mode)
        real(self, mode=mode, parents=parents, exist_ok=exist_ok)

    monkeypatch.setattr(Path, "mkdir", spy)

    with FileLock(tmp_path / "home" / "generate.lock"):
        pass

    assert modes == [0o700]
