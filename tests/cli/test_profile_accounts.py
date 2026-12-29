"""The account fingerprint of a profile, the lock per account and ``auth logout``."""

import io
import json
from contextlib import nullcontext
from pathlib import Path

import pytest

from musectl import configurator
from musectl.adapters import config_store
from musectl.adapters.lock import FileLock
from musectl.adapters.profiles import profile_dir
from musectl.adapters.session_store import SessionStore
from musectl.cli import Deps, run
from musectl.domain.history import RunStart
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem, invalid_input, network
from musectl.domain.profile import account_fingerprint
from tests.fake_conversations import ACCOUNT, FakeConversations, row
from tests.memory_history import MemoryHistory

MAIN = "main-chat-id"
FP = account_fingerprint(MAIN)


def _home() -> Path:
    return configurator.home()


def _profile(name: str, account: str | None = None) -> Path:
    folder = profile_dir(_home(), name)
    SessionStore(folder).save({"cookies": []})
    if account:
        (folder / "account").write_text(account, encoding="utf-8")
    return folder


def _deps(gateway, name: str, port: FakeConversations | None = None) -> Deps:
    store = SessionStore(profile_dir(_home(), name), root=_home())
    return Deps(
        gateway,
        nullcontext,
        MemoryHistory(),
        conversations=port,
        remove_profile=store.remove_home,
        profile=name,
    )


def _main_chat() -> FakeConversations:
    return FakeConversations(rows=[row(MAIN, primary=True)])


def _list(deps, capsys) -> dict[str, dict]:
    assert run(["auth", "list", "--json"], deps) == 0
    return {r["name"]: r for r in json.loads(capsys.readouterr().out)["profiles"]}


def test_the_fingerprint_is_a_short_hash_that_hides_the_chat_id():
    assert len(FP) == 16
    assert int(FP, 16) >= 0
    assert MAIN not in FP


def test_login_records_the_account_and_list_shows_it(gateway, capsys):
    deps = _deps(gateway, "default", _main_chat())
    assert run(["auth", "login"], deps) == 0
    assert "warning" not in capsys.readouterr().err
    entry = _list(deps, capsys)["default"]
    assert (entry["account"], entry["same_as"]) == (FP, [])


def test_login_warns_when_another_profile_holds_the_account(gateway, capsys):
    _profile("work", FP)
    deps = _deps(gateway, "second", _main_chat())
    assert run(["auth", "login", "--profile", "second"], deps) == 0
    err = capsys.readouterr().err
    assert "same Muse account as profile work" in err
    assert "OKF-010" in err
    rows = _list(deps, capsys)
    assert rows["work"]["same_as"] == ["second"]
    assert rows["second"]["same_as"] == ["work"]
    assert run(["auth", "list"], deps) == 0
    assert "same account as work" in capsys.readouterr().out


def _unreachable() -> FakeConversations:
    port = _main_chat()
    port.list_error = network("down")
    return port


@pytest.mark.parametrize(
    "port",
    [None, FakeConversations(rows=[]), _unreachable()],
    ids=["no-port", "no-main-chat", "unreachable"],
)
def test_login_without_a_readable_account_drops_the_old_one(gateway, capsys, port):
    _profile("work", FP)
    deps = _deps(gateway, "work", port)
    assert run(["auth", "login", "--profile", "work"], deps) == 0
    capsys.readouterr()
    assert _list(deps, capsys)["work"]["account"] is None


def test_the_warning_names_the_kind_of_failure_and_not_its_detail(gateway, capsys):
    assert run(["auth", "login"], _deps(gateway, "work", _unreachable())) == 0
    err = capsys.readouterr().err
    assert "the account could not be read (network)" in err
    assert "the spend limits count the runs of every profile" in err
    assert len(err.splitlines()) == 1


def test_a_damaged_account_file_is_not_used(gateway, capsys):
    _profile("work", "../../x")
    assert _list(_deps(gateway, "work"), capsys)["work"]["account"] is None


def test_profiles_of_one_account_share_a_lock():
    _profile("a", FP)
    _profile("b", FP)
    _profile("c", FP[::-1])
    configurator.use_profile("a")
    first = configurator.default_deps().lock()
    configurator.use_profile("b")
    second = configurator.default_deps().lock()
    configurator.use_profile("c")
    other = configurator.default_deps().lock()
    with first:
        with pytest.raises(MuseProblem) as exc, second:
            pass
        assert exc.value.problem.exit_code == 11
        with other:
            pass
    assert (_home() / "locks" / f"{FP}.lock").is_file()


def test_logout_removes_the_whole_profile_folder(gateway, capsys):
    folder = _profile("work", FP)
    (folder / "history.db").write_bytes(b"x")
    (folder / "extra").mkdir()
    (folder / "extra" / "file").write_text("x", encoding="utf-8")
    _profile("other")
    deps = _deps(gateway, "work")
    assert run(["auth", "logout", "--profile", "work", "--yes"], deps) == 0
    assert not folder.exists()
    assert profile_dir(_home(), "other").is_dir()


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(
    ("argv", "stdin"),
    [
        ([], io.StringIO("y\n")),  # not a terminal
        (["--json"], _Terminal("y\n")),
        ([], _Terminal("n\n")),
        ([], _Terminal("")),  # end of input
    ],
    ids=["piped", "json", "declined", "eof"],
)
def test_logout_without_confirmation_removes_nothing(gateway, monkeypatch, argv, stdin):
    folder = _profile("work")
    monkeypatch.setattr("sys.stdin", stdin)
    assert run(["auth", "logout", *argv], _deps(gateway, "work")) == 2
    assert (folder / "session.json").is_file()
    assert gateway.logged_in


_QUESTION = "Delete profile work, with its session, history and cache? [y/N] "


@pytest.mark.parametrize(
    ("stdin", "asked", "detail"),
    [
        (
            io.StringIO("y\n"),
            "",
            "auth logout deletes profile work, its history and cache; confirm with --yes",
        ),
        (_Terminal("n\n"), _QUESTION, "not confirmed; nothing was removed"),
    ],
    ids=["piped", "declined"],
)
def test_logout_says_what_it_would_delete(
    gateway, monkeypatch, capsys, stdin, asked, detail
):
    _profile("work")
    monkeypatch.setattr("sys.stdin", stdin)
    assert run(["auth", "logout"], _deps(gateway, "work")) == 2
    err = capsys.readouterr().err
    assert err.startswith(asked + "{")
    assert json.loads(err.removeprefix(asked))["detail"] == detail


@pytest.mark.parametrize("answer", ["y\n", "YES\n"])
def test_logout_asks_on_a_terminal(gateway, monkeypatch, capsys, answer):
    folder = _profile("work")
    monkeypatch.setattr("sys.stdin", _Terminal(answer))
    assert run(["auth", "logout"], _deps(gateway, "work")) == 0
    assert "work" in capsys.readouterr().err
    assert not folder.exists()


def test_logout_during_a_generation_is_busy_and_removes_nothing(gateway):
    folder = _profile("work", FP)
    configurator.use_profile("work")
    lock = configurator.default_deps().lock
    deps = _deps(gateway, "work")
    deps = Deps(
        gateway,
        lock,
        MemoryHistory(),
        remove_profile=deps.remove_profile,
        profile="work",
    )
    with FileLock(_home() / "locks" / f"{FP}.lock"):
        assert run(["auth", "logout", "--yes"], deps) == 11
    assert (folder / "session.json").is_file()


def test_logout_forgets_a_stored_choice_of_the_removed_profile(gateway, capsys):
    _profile("work")
    _profile("denon82")
    deps = _deps(gateway, "denon82")
    assert run(["auth", "use", "denon82"], deps) == 0
    assert run(["auth", "logout", "--profile", "denon82", "--yes"], deps) == 0
    assert "MUSECTL_PROFILE" not in (_home() / ".env").read_text(encoding="utf-8")
    capsys.readouterr()
    assert _list(deps, capsys)["work"]["current"] is True


def test_logout_keeps_a_stored_choice_of_another_profile(gateway):
    _profile("work")
    _profile("denon82")
    deps = _deps(gateway, "denon82")
    assert run(["auth", "use", "work"], deps) == 0
    assert run(["auth", "logout", "--profile", "denon82", "-y"], deps) == 0
    assert "MUSECTL_PROFILE=work" in (_home() / ".env").read_text(encoding="utf-8")


def test_removal_that_cannot_finish_is_busy_and_can_be_repeated(monkeypatch):
    folder = _profile("work")
    (folder / "history.db").write_bytes(b"x")
    store = SessionStore(folder)
    real = Path.unlink

    def held(self, *args, **kwargs):
        if self.name == "history.db":
            raise PermissionError("held")
        real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", held)
    with pytest.raises(MuseProblem) as exc:
        store.remove_home()
    assert exc.value.problem.exit_code == 11
    assert not (folder / "session.json").exists()  # the credentials go first
    monkeypatch.setattr(Path, "unlink", real)
    store.remove_home()
    assert not folder.exists()
    store.remove_home()  # nothing left is not a failure


def test_saving_a_new_session_forgets_the_old_account():
    folder = _profile("work", FP)
    SessionStore(folder).save({"cookies": []})
    assert not (folder / "account").exists()


def test_an_account_that_cannot_be_saved_does_not_fail_the_sign_in(
    gateway, monkeypatch, capsys
):
    def refuse(name, fingerprint):
        raise PermissionError("held")

    monkeypatch.setattr(configurator, "save_account", refuse)
    deps = _deps(gateway, "default", _main_chat())
    assert run(["auth", "login"], deps) == 0
    assert "warning" in capsys.readouterr().err


def test_the_profile_lock_still_holds_once_the_account_is_known():
    folder = _profile("work")
    configurator.use_profile("work")
    lock = configurator.default_deps().lock
    with lock():  # a generation that started before the account was saved
        (folder / "account").write_text(FP, encoding="utf-8")
        with pytest.raises(MuseProblem) as exc, lock():
            pass
    assert exc.value.problem.exit_code == 11


def test_a_running_process_refuses_to_generate_for_a_deleted_profile():
    folder = _profile("work")
    configurator.use_profile("work")
    deps = configurator.default_deps()  # as an MCP server holds them
    assert deps.remove_profile is not None
    deps.remove_profile()
    with pytest.raises(MuseProblem) as exc, deps.lock():
        pass
    assert exc.value.problem.exit_code == 3
    assert not folder.exists()


def test_the_folder_is_not_emptied_under_a_running_generation():
    folder = _profile("work")
    (folder / "history.db").write_bytes(b"x")
    configurator.use_profile("work")
    deps = configurator.default_deps()
    assert deps.remove_profile is not None
    with deps.lock():
        with pytest.raises(MuseProblem) as exc:
            deps.remove_profile()
        assert (folder / "history.db").exists()
    assert exc.value.problem.exit_code == 11


def test_logout_warns_when_a_setting_still_names_the_removed_profile(
    gateway, monkeypatch, capsys
):
    _profile("work")
    monkeypatch.setenv("MUSECTL_PROFILE", "work")
    assert run(["auth", "logout", "--yes"], _deps(gateway, "work")) == 0
    assert "MUSECTL_PROFILE still names work" in capsys.readouterr().err


def test_logout_of_a_profile_without_a_folder_says_so(gateway, capsys):
    assert run(["auth", "logout", "--yes"], _deps(gateway, "default")) == 0
    assert "no profile folder" in capsys.readouterr().out


def test_logout_removes_a_folder_whose_databases_were_in_use(capsys):
    folder = _profile("work", FP)
    configurator.use_profile("work")
    history = configurator.history(folder)
    history.start(RunStart("voice tts", MediaKind.AUDIO, "prompt", "cli"))
    cache = configurator.cache(folder)
    cache.remember_account_key(ACCOUNT)
    assert (folder / "history.db").is_file()
    assert (folder / "cache.db").is_file()
    argv = ["auth", "logout", "--profile", "work", "--yes"]
    assert run(argv, configurator.default_deps) == 0
    assert not folder.exists()


def test_a_server_started_before_the_first_sign_in_refuses_after_logout():
    configurator.use_profile("late", create=True)
    deps = configurator.default_deps()  # no folder yet
    with pytest.raises(MuseProblem) as exc, deps.lock():
        pass
    assert exc.value.problem.exit_code == 3
    assert not profile_dir(_home(), "late").exists()


def test_logout_removes_a_profile_that_is_not_signed_in():
    folder = profile_dir(_home(), "half")
    folder.mkdir(parents=True)
    argv = ["auth", "logout", "--profile", "half", "--yes"]
    assert run(argv, configurator.default_deps) == 0
    assert not folder.exists()


def test_a_settings_file_that_cannot_be_written_only_warns(
    gateway, monkeypatch, capsys
):
    _profile("work")
    deps = _deps(gateway, "work")
    assert run(["auth", "use", "work"], deps) == 0

    def refuse(name, *, local):
        raise invalid_input("is a symbolic link")

    monkeypatch.setattr(config_store, "unset_value", refuse)
    assert run(["auth", "logout", "--yes"], deps) == 0
    assert "warning" in capsys.readouterr().err
