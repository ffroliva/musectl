import errno
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

from musectl.adapters.lock import FileLock
from musectl.adapters.session_store import (
    SESSION_DOMAINS,
    SessionStore,
    keep_session_domains,
)
from musectl.domain.problem import MuseProblem, NotSent


def test_save_round_trips_and_leaves_no_temporary_file(tmp_path):
    store = SessionStore(tmp_path / "home")
    state = {"cookies": [{"name": "session", "value": "secret"}]}

    store.save(state)

    assert store.read() == state
    if sys.platform != "win32":
        assert json.loads(store.state_path.read_text(encoding="utf-8")) == state
    assert list(store.home.iterdir()) == [store.state_path]


def test_save_uses_user_only_permissions_on_posix(tmp_path):
    store = SessionStore(tmp_path / "home")

    store.save({"cookies": []})

    if os.name == "posix":
        assert store.state_path.stat().st_mode & 0o777 == 0o600


def test_save_removes_temporary_file_when_serialization_fails(tmp_path):
    store = SessionStore(tmp_path / "home")

    try:
        store.save({"bad": object()})
    except TypeError:
        pass
    else:
        raise AssertionError("serialization should fail")

    assert list(store.home.iterdir()) == []


def test_delete_removes_state_and_profile_and_reports_state_presence(tmp_path):
    store = SessionStore(tmp_path / "home")
    store.save({"cookies": []})
    (store.profile_dir / "Default").mkdir(parents=True)
    (store.profile_dir / "profile.txt").write_text("profile", encoding="utf-8")

    assert store.delete() is True
    assert not store.state_path.exists()
    assert not store.profile_dir.exists()
    assert store.delete() is False


def test_a_profile_folder_that_is_not_a_browser_profile_is_kept(tmp_path):
    store = SessionStore(tmp_path / "home")
    store.profile_dir.mkdir(parents=True)
    (store.profile_dir / "notes.txt").write_text("mine", encoding="utf-8")

    with store.login_profile():
        pass
    store.delete()

    assert (store.profile_dir / "notes.txt").read_text(encoding="utf-8") == "mine"


def _logged_in_store(tmp_path):
    store = SessionStore(tmp_path / "home")
    store.save({"cookies": []})
    (store.profile_dir / "Default").mkdir(parents=True)
    (store.profile_dir / "Cookies").write_text("cookie", encoding="utf-8")
    return store


def _hold(monkeypatch, name):
    """Make ``name`` undeletable, as a file held by a running browser is on Windows."""
    real = os.unlink

    def unlink(path, *args, **kwargs):
        if os.path.basename(path) == name:
            raise PermissionError(errno.EACCES, "in use", str(path))
        real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)


@pytest.mark.parametrize(
    ("held", "item"), [("Cookies", "profile"), ("session.json", "session")]
)
def test_delete_reports_busy_when_an_item_cannot_be_removed(
    tmp_path, monkeypatch, held, item
):
    store = _logged_in_store(tmp_path)
    _hold(monkeypatch, held)

    with pytest.raises(MuseProblem) as exc:
        store.delete()

    assert exc.value.problem.exit_code == 11
    assert item in exc.value.problem.detail
    assert str(tmp_path) not in exc.value.problem.detail
    assert store.state_path.exists()  # so a retry of logout still finds a session


def test_delete_treats_a_session_that_vanishes_as_absent(tmp_path, monkeypatch):
    store = _logged_in_store(tmp_path)
    real = shutil.rmtree

    def rmtree_then_vanish(*args, **kwargs):
        real(*args, **kwargs)
        store.state_path.unlink()  # another logout won the race

    monkeypatch.setattr(shutil, "rmtree", rmtree_then_vanish)

    assert store.delete() is False
    assert not store.state_path.exists()


def test_delete_removes_a_temp_file_left_by_a_killed_save(tmp_path):
    store = _logged_in_store(tmp_path)
    leftover = store.home / "session-abc123.tmp"
    leftover.write_text('{"cookies": ["live"]}', encoding="utf-8")

    assert store.delete() is True
    assert not leftover.exists()


def _spy_mkdir(monkeypatch):
    modes = {}
    real = Path.mkdir

    def mkdir(self, mode=0o777, parents=False, exist_ok=False):
        modes[self.name] = mode
        real(self, mode=mode, parents=parents, exist_ok=exist_ok)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    return modes


def test_save_creates_the_home_for_the_user_only(tmp_path, monkeypatch):
    modes = _spy_mkdir(monkeypatch)

    SessionStore(tmp_path / "home").save({"cookies": []})

    assert modes["home"] == 0o700


def test_login_profile_creates_home_and_profile_for_the_user_only(
    tmp_path, monkeypatch
):
    store = SessionStore(tmp_path / "home")
    modes = _spy_mkdir(monkeypatch)
    made = []
    real = os.mkdir

    def mkdir(path, mode=0o777, *args, **kwargs):
        made.append((os.path.basename(path), mode))
        real(path, mode, *args, **kwargs)

    monkeypatch.setattr(os, "mkdir", mkdir)

    with store.login_profile() as profile:
        assert profile.is_dir()

    assert modes == {"home": 0o700}
    assert (profile.name, 0o700) in made


def test_delete_keeps_files_that_save_did_not_make(tmp_path):
    store = _logged_in_store(tmp_path)
    notes = store.home / "session-notes.md"
    notes.write_text("mine", encoding="utf-8")

    assert store.delete() is True
    assert notes.exists()


def _cookie(domain):
    return {"name": "c", "value": "secret", "domain": domain, "path": "/"}


def test_state_keeps_only_allowed_domains():
    state = {
        "cookies": [
            _cookie("muse.ai"),
            _cookie(".muse.ai"),
            _cookie("facebook.com"),
            _cookie("evilmuse.ai"),
        ],
        "origins": [
            {"origin": "https://muse.ai", "localStorage": []},
            {"origin": "https://www.muse.ai", "localStorage": []},
            {"origin": "https://www.facebook.com", "localStorage": []},
            {"origin": "https://evilmuse.ai", "localStorage": []},
        ],
    }

    kept_state, kept, dropped = keep_session_domains(state, SESSION_DOMAINS)

    assert SESSION_DOMAINS == ("muse.ai",)
    assert [c["domain"] for c in kept_state["cookies"]] == ["muse.ai", ".muse.ai"]
    assert [o["origin"] for o in kept_state["origins"]] == [
        "https://muse.ai",
        "https://www.muse.ai",
    ]
    assert kept == [".muse.ai", "muse.ai"]
    assert dropped == ["evilmuse.ai", "facebook.com"]
    assert len(state["cookies"]) == 4  # pure: the input is not changed


def test_state_filter_matches_hosts_with_a_port_and_any_case():
    state = {
        "cookies": [_cookie("127.0.0.1"), _cookie("Sub.Muse.AI")],
        "origins": [{"origin": "http://127.0.0.1:8123", "localStorage": []}],
    }

    kept_state, kept, dropped = keep_session_domains(state, ("127.0.0.1",))

    assert kept == ["127.0.0.1"]
    assert dropped == ["Sub.Muse.AI"]
    assert kept_state["origins"] == state["origins"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_existing_loose_home_is_tightened(tmp_path):
    store = SessionStore(tmp_path / "home")
    store.home.mkdir(mode=0o755)
    os.chmod(store.home, 0o755)  # noqa: S103 - the loose home under test
    store.state_path.write_text("{}", encoding="utf-8")
    os.chmod(store.state_path, 0o644)

    store.save({"cookies": []})

    assert store.home.stat().st_mode & 0o777 == 0o700
    assert store.state_path.stat().st_mode & 0o777 == 0o600


def test_save_tightens_an_existing_home(tmp_path, monkeypatch):
    """Runs on every platform: the chmod call is what POSIX needs."""
    store = SessionStore(tmp_path / "home")
    store.home.mkdir()
    calls = []
    monkeypatch.setattr(os, "chmod", lambda path, mode: calls.append((path, mode)))

    store.save({"cookies": []})

    assert (store.home, 0o700) in calls


def test_login_profile_is_removed_after_login(tmp_path, monkeypatch):
    store = SessionStore(tmp_path / "home")
    modes = _spy_mkdir(monkeypatch)

    with store.login_profile() as profile:
        assert profile.is_dir()
        assert profile.parent == store.home
        (profile / "Cookies").write_text("cookie", encoding="utf-8")

    assert not profile.exists()
    assert modes["home"] == 0o700
    if os.name == "posix":
        assert profile.parent.stat().st_mode & 0o777 == 0o700


def test_login_profile_is_created_for_the_user_only(tmp_path, monkeypatch):
    store = SessionStore(tmp_path / "home")
    created = []
    real = tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        created.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)

    with store.login_profile() as profile:
        assert created == [{"dir": store.home, "prefix": "musectl-profile-"}]
        if os.name == "posix":
            assert profile.stat().st_mode & 0o777 == 0o700


def test_login_profile_is_removed_when_login_fails(tmp_path):
    store = SessionStore(tmp_path / "home")

    with pytest.raises(RuntimeError), store.login_profile() as profile:
        raise RuntimeError("login failed")

    assert not profile.exists()


def test_login_profile_waits_for_a_closing_browser(tmp_path, monkeypatch):
    store = SessionStore(tmp_path / "home")
    real = os.unlink
    held = [3]  # the browser releases the file after three attempts
    monkeypatch.setattr(time, "sleep", lambda s: None)

    def unlink(path, *args, **kwargs):
        if os.path.basename(path) == "Cookies" and held[0]:
            held[0] -= 1
            raise PermissionError(errno.EACCES, "in use", str(path))
        real(path, *args, **kwargs)

    with store.login_profile() as profile:
        (profile / "Cookies").write_text("cookie", encoding="utf-8")
        monkeypatch.setattr(os, "unlink", unlink)

    assert not profile.exists()


def test_login_profile_held_by_a_browser_is_busy(tmp_path, monkeypatch):
    store = SessionStore(tmp_path / "home")
    monkeypatch.setattr(time, "sleep", lambda s: None)

    def use_profile():
        with store.login_profile() as profile:
            (profile / "Cookies").write_text("cookie", encoding="utf-8")
            _hold(monkeypatch, "Cookies")

    with pytest.raises(MuseProblem) as exc:
        use_profile()

    assert exc.value.problem.exit_code == 11
    assert "profile" in exc.value.problem.detail
    assert str(tmp_path) not in exc.value.problem.detail


def test_old_profile_dir_removed_on_login_and_logout(tmp_path):
    store = _logged_in_store(tmp_path)  # holds the old persistent profile/

    with store.login_profile():
        assert not store.profile_dir.exists()

    (store.profile_dir / "Default").mkdir(parents=True)
    (store.profile_dir / "Cookies").write_text("cookie", encoding="utf-8")
    left = store.home / "musectl-profile-killed"  # a login killed mid-way
    left.mkdir()
    (left / "Cookies").write_text("cookie", encoding="utf-8")

    assert store.delete() is True
    assert not store.profile_dir.exists()
    assert not left.exists()


def test_login_removes_profiles_left_by_a_killed_login(tmp_path):
    store = SessionStore(tmp_path / "home")
    left = store.home / "musectl-profile-killed"
    left.mkdir(parents=True)
    (left / "Cookies").write_text("cookie", encoding="utf-8")

    with store.login_profile() as profile:
        assert not left.exists()
        assert profile.is_dir()


def test_a_second_login_is_busy_and_keeps_the_running_login_profile(tmp_path):
    store = SessionStore(tmp_path / "home")

    with store.login_profile() as running:
        with pytest.raises(MuseProblem) as exc, store.login_profile():
            pass
        assert running.is_dir()

    assert exc.value.problem.exit_code == 11
    assert "sign-in" in exc.value.problem.detail
    assert str(tmp_path) not in exc.value.problem.detail


def test_a_failed_profile_clean_up_keeps_the_login_error(tmp_path, monkeypatch):
    store = SessionStore(tmp_path / "home")
    monkeypatch.setattr(time, "sleep", lambda s: None)

    def use_profile():
        with store.login_profile() as profile:
            (profile / "Cookies").write_text("cookie", encoding="utf-8")
            _hold(monkeypatch, "Cookies")
            raise RuntimeError("login failed")

    with pytest.raises(RuntimeError, match="login failed"):
        use_profile()


def test_a_file_named_like_a_profile_is_not_a_profile(tmp_path):
    store = _logged_in_store(tmp_path)
    notes = store.home / "profile-notes.txt"
    notes.write_text("mine", encoding="utf-8")

    with store.login_profile():
        pass
    assert store.delete() is True

    assert not store.state_path.exists()
    assert notes.read_text(encoding="utf-8") == "mine"


def test_save_makes_the_temporary_file_user_only_before_moving_it(
    tmp_path, monkeypatch
):
    """Runs on every platform: mkstemp's mode is reduced by the umask on POSIX."""
    store = SessionStore(tmp_path / "home")
    calls = []
    real_chmod, real_replace = os.chmod, os.replace

    def chmod(path, mode):
        calls.append(("chmod", Path(path).suffix, mode))
        real_chmod(path, mode)

    def replace(source, target):
        calls.append(("replace", Path(source).suffix, None))
        real_replace(source, target)

    monkeypatch.setattr(os, "chmod", chmod)
    monkeypatch.setattr(os, "replace", replace)

    store.save({"cookies": []})

    assert calls[-2:] == [("chmod", ".tmp", 0o600), ("replace", ".tmp", None)]


@pytest.mark.parametrize("step", ["mkdir", "chmod"])
def test_a_home_that_cannot_be_secured_is_invalid_input(tmp_path, monkeypatch, step):
    store = SessionStore(tmp_path / "home")
    store.home.mkdir()

    def refuse(path, *args, **kwargs):
        raise PermissionError(errno.EPERM, "Operation not permitted", str(path))

    target = (Path, "mkdir") if step == "mkdir" else (os, "chmod")
    monkeypatch.setattr(*target, refuse)

    with pytest.raises(MuseProblem) as exc:
        store.save({"cookies": []})

    assert exc.value.problem.exit_code == 2
    assert str(tmp_path) not in json.dumps(exc.value.problem.to_dict())
    assert not store.state_path.exists()


def _old_profile(home, name):
    """A sign-in profile as Chromium leaves it: cookies under ``Default/``."""
    folder = home / name
    (folder / "Default" / "Network").mkdir(parents=True)
    (folder / "Default" / "Network" / "Cookies").write_text("cookie", "utf-8")
    return folder


@pytest.mark.parametrize("action", ["login", "logout"])
def test_only_profiles_that_musectl_made_are_removed(tmp_path, action):
    store = _logged_in_store(tmp_path)
    ours = [
        _old_profile(store.home, "profile-a1b2_c3d"),  # as 0.2.0rc1 named them
        _old_profile(store.home, "musectl-profile-zz"),
    ]
    theirs = [
        _old_profile(store.home, "profile-backup"),  # not a mkdtemp name
        store.home / "profile-pictures",  # the shape, but not a browser profile
    ]
    theirs[1].mkdir()
    (theirs[1] / "photo.png").write_bytes(b"mine")

    if action == "login":
        with store.login_profile():
            pass
    else:
        store.delete()

    assert [p for p in ours if p.exists()] == []
    assert [p for p in theirs if not p.exists()] == []


def test_logout_during_a_sign_in_is_busy_and_keeps_the_session(tmp_path):
    store = _logged_in_store(tmp_path)

    with store.login_profile() as running:
        with pytest.raises(MuseProblem) as exc:
            store.delete()
        assert running.is_dir()

    assert exc.value.problem.type.endswith("#busy")
    assert "sign-in" in exc.value.problem.detail
    assert store.state_path.is_file()


def test_logout_without_a_home_creates_nothing(tmp_path):
    store = SessionStore(tmp_path / "home")

    assert store.delete() is False
    assert not store.home.exists()


def test_cookie_header_only_muse_domains(tmp_path):
    store = SessionStore(tmp_path / "home")
    store.save(
        {
            "cookies": [
                {"name": "a", "value": "1", "domain": "muse.ai", "path": "/"},
                {"name": "b", "value": "2", "domain": ".muse.ai", "path": "/"},
                {"name": "c", "value": "3", "domain": "app.muse.ai", "path": "/"},
                {"name": "d", "value": "4", "domain": ".Sub.Muse.AI", "path": "/"},
                {"name": "fb", "value": "no", "domain": "facebook.com", "path": "/"},
                {"name": "evil", "value": "no", "domain": "evilmuse.ai", "path": "/"},
                {"name": "", "value": "empty-name", "domain": "muse.ai", "path": "/"},
                {"name": "bad\r\n", "value": "x", "domain": "muse.ai", "path": "/"},
                {"name": "badval", "value": "x\ny", "domain": "muse.ai", "path": "/"},
                {"name": "nodom", "value": "x"},
                "not-a-dict",
            ]
        }
    )

    assert store.cookie_header() == "a=1; b=2; c=3; d=4"
    assert store.cookie_header("facebook.com") == "fb=no"
    assert store.cookie_header("example.com") == ""


def test_cookie_header_missing_session_is_not_logged_in_not_sent(tmp_path):
    store = SessionStore(tmp_path / "home")

    with pytest.raises(NotSent) as exc:
        store.cookie_header()

    assert exc.value.problem.type.endswith("#not-logged-in")
    assert str(tmp_path) not in exc.value.problem.detail


@pytest.mark.parametrize("raw", ["{broken", "[]", '{"cookies": "nope"}'])
def test_cookie_header_unreadable_session_is_not_logged_in_not_sent(tmp_path, raw):
    store = SessionStore(tmp_path / "home")
    store.home.mkdir(parents=True)
    store.state_path.write_text(raw, encoding="utf-8")

    with pytest.raises(NotSent) as exc:
        store.cookie_header()

    assert exc.value.problem.type.endswith("#not-logged-in")
    assert str(tmp_path) not in exc.value.problem.detail


def test_cookie_header_io_error_is_not_logged_in_not_sent(tmp_path, monkeypatch):
    store = SessionStore(tmp_path / "home")
    store.save({"cookies": []})

    def fail_read(self, *args, **kwargs):
        raise PermissionError(errno.EACCES, "denied", str(self))

    monkeypatch.setattr(Path, "read_bytes", fail_read)

    with pytest.raises(NotSent) as exc:
        store.cookie_header()

    assert exc.value.problem.type.endswith("#not-logged-in")
    assert str(tmp_path) not in exc.value.problem.detail


def _cancelled_sign_in(home: Path) -> None:
    with pytest.raises(KeyboardInterrupt), SessionStore(home).login_profile():
        raise KeyboardInterrupt


def test_a_cancelled_sign_in_leaves_no_new_profile_folder(tmp_path):
    _cancelled_sign_in(tmp_path / "profile_wrk")
    assert list(tmp_path.iterdir()) == []


def test_a_cancelled_sign_in_keeps_a_folder_that_was_there(tmp_path):
    home = tmp_path / "profile_work"
    home.mkdir()
    (home / "history.db").write_text("rows")
    _cancelled_sign_in(home)
    assert (home / "history.db").read_text() == "rows"


def test_a_home_that_cannot_be_made_keeps_its_own_error(tmp_path):
    (tmp_path / "file").write_text("")
    with (
        pytest.raises(MuseProblem) as exc,
        SessionStore(tmp_path / "file" / "home").login_profile(),
    ):
        pass
    assert "cannot be made private" in exc.value.problem.detail


def _dpapi_protect_with_entropy(data: bytes, entropy: bytes) -> bytes:
    """Encrypt with Windows DPAPI plus extra entropy, so normal unprotect refuses it."""
    if sys.platform != "win32":
        raise RuntimeError("Windows only")
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.c_void_p)]

    src = ctypes.create_string_buffer(data, len(data))
    ent = ctypes.create_string_buffer(entropy, len(entropy))
    in_blob = DataBlob(len(data), ctypes.cast(src, ctypes.c_void_p))
    ent_blob = DataBlob(len(entropy), ctypes.cast(ent, ctypes.c_void_p))
    out_blob = DataBlob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    assert ok
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_save_protects_session_bytes_on_windows(tmp_path):
    store = SessionStore(tmp_path / "home")
    state = {
        "cookies": [
            {
                "name": "muse_tok",
                "value": "invented-cookie-value-99",
                "domain": "muse.ai",
                "path": "/",
            }
        ],
        "origins": [],
    }

    store.save(state)
    raw = store.state_path.read_bytes()

    assert b"invented-cookie-value-99" not in raw
    with pytest.raises(ValueError):
        json.loads(raw)
    assert store.read() == state
    assert store.cookie_header() == "muse_tok=invented-cookie-value-99"
    assert list(store.home.iterdir()) == [store.state_path]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_legacy_plain_session_is_read_and_migrated_on_windows(tmp_path):
    store = SessionStore(tmp_path / "home")
    store.home.mkdir(parents=True)
    state = {
        "cookies": [
            {
                "name": "legacy",
                "value": "legacy-cookie-42",
                "domain": "muse.ai",
                "path": "/",
            }
        ],
        "origins": [],
    }
    store.state_path.write_text(json.dumps(state), encoding="utf-8")

    assert store.read() == state
    migrated = store.state_path.read_bytes()
    assert b"legacy-cookie-42" not in migrated
    with pytest.raises(ValueError):
        json.loads(migrated)
    assert store.read() == state
    assert store.cookie_header() == "legacy=legacy-cookie-42"

    updated = {
        "cookies": [
            {
                "name": "legacy",
                "value": "updated-cookie-84",
                "domain": "muse.ai",
                "path": "/",
            }
        ],
        "origins": [],
    }
    store.save(updated)
    assert b"updated-cookie-84" not in store.state_path.read_bytes()
    assert store.read() == updated


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_legacy_plain_session_migrates_while_generation_lock_is_held(tmp_path):
    store = SessionStore(tmp_path / "home")
    store.home.mkdir(parents=True)
    state = {
        "cookies": [
            {
                "name": "gen",
                "value": "legacy-gen-11",
                "domain": "muse.ai",
                "path": "/",
            }
        ],
        "origins": [],
    }
    store.state_path.write_text(json.dumps(state), encoding="utf-8")

    with FileLock(store.lock_path):
        assert store.read() == state

    assert b"legacy-gen-11" not in store.state_path.read_bytes()
    assert store.read() == state


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_legacy_plain_session_still_reads_when_migration_fails(tmp_path, monkeypatch):
    store = SessionStore(tmp_path / "home")
    store.home.mkdir(parents=True)
    state = {
        "cookies": [
            {
                "name": "locked",
                "value": "legacy-locked-7",
                "domain": "muse.ai",
                "path": "/",
            }
        ],
        "origins": [],
    }
    plain = json.dumps(state).encode("utf-8")
    store.state_path.write_bytes(plain)

    with FileLock(store.login_lock_path):
        assert store.read() == state
    assert store.state_path.read_bytes() == plain

    def fail_replace(src, dst):
        raise PermissionError(errno.EACCES, "denied", str(dst))

    monkeypatch.setattr(os, "replace", fail_replace)
    assert store.read() == state
    assert store.state_path.read_bytes() == plain
    assert list(store.home.glob("session-*.tmp")) == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
@pytest.mark.parametrize("kind", ["damaged", "foreign"])
def test_damaged_and_foreign_protected_session_is_not_logged_in_not_sent(
    tmp_path, kind
):
    store = SessionStore(tmp_path / "home")
    cookie_value = "invented-foreign-value-77"
    state = {
        "cookies": [
            {"name": "sid", "value": cookie_value, "domain": "muse.ai", "path": "/"}
        ],
        "origins": [],
    }
    store.save(state)
    saved = store.state_path.read_bytes()
    if kind == "damaged":
        bad = saved[:-1] + bytes([saved[-1] ^ 0xFF])
    else:
        header = saved.split(b"\x00", 1)[0] + b"\x00"
        bad = header + _dpapi_protect_with_entropy(
            json.dumps(state).encode("utf-8"), b"other-user-entropy"
        )
    store.state_path.write_bytes(bad)

    for call in (store.read, store.cookie_header):
        with pytest.raises(NotSent) as exc:
            call()
        body = json.dumps(exc.value.problem.to_dict())
        assert exc.value.problem.type.endswith("#not-logged-in")
        assert exc.value.problem.exit_code == 3
        assert "auth login" in exc.value.problem.remediation
        assert cookie_value not in body
        assert str(tmp_path) not in body
        assert "DPAPI" not in body
        assert "Crypt" not in body

    assert store.state_path.read_bytes() == bad


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_non_windows_saves_and_reads_plain_json(tmp_path, monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    store = SessionStore(tmp_path / "home")
    state = {
        "cookies": [
            {
                "name": "posix_tok",
                "value": "plain-posix-val",
                "domain": "muse.ai",
                "path": "/",
            }
        ],
        "origins": [],
    }

    store.save(state)
    raw = store.state_path.read_bytes()

    assert json.loads(raw.decode("utf-8")) == state
    assert store.read() == state
    assert store.cookie_header() == "posix_tok=plain-posix-val"
    assert store.state_path.read_bytes() == raw


@pytest.mark.parametrize("failure", [OSError("disk full"), KeyboardInterrupt()])
def test_interrupted_save_keeps_existing_session_and_removes_temp_file(
    tmp_path, monkeypatch, failure
):
    store = SessionStore(tmp_path / "home")
    first = {"cookies": [{"name": "a", "value": "first-tok", "domain": "muse.ai"}]}
    second = {"cookies": [{"name": "a", "value": "second-tok", "domain": "muse.ai"}]}
    store.save(first)
    before = store.state_path.read_bytes()

    def fail_replace(src, dst):
        raise failure

    monkeypatch.setattr(os, "replace", fail_replace)

    with pytest.raises(type(failure)):
        store.save(second)

    assert store.state_path.read_bytes() == before
    assert store.read() == first
    assert list(store.home.glob("session-*.tmp")) == []
