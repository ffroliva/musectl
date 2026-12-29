import json
import os
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

import pytest

from musectl.adapters.sqlite import CacheStore
from musectl.cli import Deps, run
from musectl.domain.problem import (
    NO_CHAT_DETAIL,
    NO_SESSION_DETAIL,
    network,
    protocol_changed,
)
from tests.cli.test_telemetry_recording import _latest_counters
from tests.fake_conversations import ACCOUNT, FakeConversations, row
from tests.memory_history import MemoryHistory


def test_auth_login_calls_gateway_with_five_minute_timeout(deps, gateway):
    assert run(["auth", "login"], deps) == 0
    assert gateway.logins == [300.0]


def test_auth_login_supports_json(deps, capsys):
    assert run(["auth", "login", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok",
        "profile": "default",
        "logged_in": True,
        "cookie_domains_kept": [".muse.ai"],
        "cookie_domains_dropped": ["facebook.com"],
    }


def test_auth_login_names_kept_and_dropped_domains(deps, capsys):
    assert run(["auth", "login"], deps) == 0
    out = capsys.readouterr().out
    assert ".muse.ai" in out
    assert "facebook.com" in out


def test_auth_status_returns_logged_in_data(deps, capsys):
    assert run(["auth", "status", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok",
        "profile": "default",
        "logged_in": True,
        "transport": "browser",
    }


def test_auth_status_reports_not_logged_in(deps, gateway, capsys):
    gateway.logged_in = False

    assert run(["auth", "status", "--json"], deps) == 3
    assert json.loads(capsys.readouterr().out)["error"]["type"].endswith(
        "#not-logged-in"
    )


def test_auth_status_uses_the_same_cause_text(deps, gateway, capsys):
    gateway.logged_in = False

    assert run(["auth", "status", "--json"], deps) == 3
    detail = json.loads(capsys.readouterr().out)["error"]["detail"]
    assert detail == NO_CHAT_DETAIL
    lower = detail.lower()
    assert "expired" in lower
    assert "slow" in lower
    assert "changed its page" in lower


@pytest.mark.parametrize("removed", [True, False])
def test_auth_logout_reports_local_removal(deps, capsys, removed):
    deps.gateway.logged_in = removed

    assert run(["auth", "logout", "--json", "--yes"], deps) == 0
    output = capsys.readouterr().out
    assert json.loads(output) == {
        "status": "ok",
        "profile": "default",
        "removed": removed,
    }


def test_auth_logout_explains_muse_session_is_not_revoked(deps, capsys):
    assert run(["auth", "logout", "--yes"], deps) == 0
    assert "not revoked" in capsys.readouterr().out.lower()


def test_auth_requires_a_subcommand(deps):
    with pytest.raises(SystemExit) as exc:
        run(["auth"], deps)

    assert exc.value.code == 2


@pytest.fixture
def noise(gateway):
    port = FakeConversations()
    return port, Deps(gateway, nullcontext, MemoryHistory(), session=port)


def test_auth_status_prefers_noise_when_it_is_available(noise, gateway, capsys):
    port, deps = noise
    gateway.logged_in = False  # the browser would say no
    assert run(["auth", "status", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["transport"] == "noise"
    assert port.calls == [("check_session",)]


def test_auth_status_over_noise_reports_not_logged_in(noise, capsys):
    port, deps = noise
    port.logged_in = False
    assert run(["auth", "status", "--json"], deps) == 3
    detail = json.loads(capsys.readouterr().out)["error"]["detail"]
    # The Noise transport opens no page, so the cause must not name the chat box.
    assert "chat box" not in detail
    assert detail == NO_SESSION_DETAIL
    # The check cannot tell a missing, an unreadable and a refused session apart.
    for cause in ("missing", "cannot be read", "no longer accepted"):
        assert cause in detail


def test_auth_status_falls_back_to_the_browser_with_one_stderr_line(noise, capsys):
    port, deps = noise
    port.error = network.not_sent("down")
    assert run(["auth", "status", "--json"], deps) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["transport"] == "browser"
    assert captured.err == (
        "noise transport unavailable (network: down); using the browser\n"
    )
    counters = _latest_counters(Path(os.environ["MUSECTL_HOME"]))
    assert counters["fallback"] == {"used": 1}
    assert counters["transport"] == {"browser": 1}


def test_auth_status_does_not_fall_back_for_an_explicit_transport(noise, capsys):
    port, deps = noise
    port.error = protocol_changed.not_sent("changed")
    assert run(["--transport", "noise", "auth", "status"], deps) != 0
    assert "using the browser" not in capsys.readouterr().err


def test_auth_status_can_be_forced_to_the_browser(noise, capsys):
    port, deps = noise
    assert run(["--transport", "browser", "auth", "status", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["transport"] == "browser"
    assert port.calls == []


def test_auth_status_noise_without_a_noise_port_exits_two(deps, capsys):
    assert run(["--transport", "noise", "auth", "status"], deps) == 2
    assert "Noise transport" in capsys.readouterr().err


def test_the_transport_can_come_from_the_environment(noise, monkeypatch, capsys):
    port, deps = noise
    monkeypatch.setenv("MUSECTL_TRANSPORT", "browser")
    assert run(["auth", "status", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["transport"] == "browser"
    assert port.calls == []


def test_the_flag_beats_the_environment(noise, monkeypatch, capsys):
    monkeypatch.setenv("MUSECTL_TRANSPORT", "browser")
    assert run(["--transport", "noise", "auth", "status", "--json"], noise[1]) == 0
    assert json.loads(capsys.readouterr().out)["transport"] == "noise"


def test_the_transport_can_come_from_the_config_file(noise, monkeypatch, capsys):
    from musectl.adapters.dotenv_file import write

    monkeypatch.delenv("MUSECTL_TRANSPORT", raising=False)
    write(Path(os.environ["MUSECTL_HOME"]) / ".env", "MUSECTL_TRANSPORT", "browser")
    port, deps = noise
    assert run(["auth", "status", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["transport"] == "browser"
    assert port.calls == []
    monkeypatch.setenv("MUSECTL_TRANSPORT", "noise")  # the environment wins
    assert run(["auth", "status", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["transport"] == "noise"


def test_a_bad_environment_value_is_a_usage_error(deps, monkeypatch, capsys):
    monkeypatch.setenv("MUSECTL_TRANSPORT", "carrier-pigeon")
    assert run(["auth", "status"], deps) == 2
    assert "MUSECTL_TRANSPORT" in capsys.readouterr().err


def test_a_bad_flag_value_is_a_usage_error(deps, capsys):
    with pytest.raises(SystemExit) as exc:
        run(["--transport", "pigeon", "auth", "status"], deps)
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_auth_logout_purges_the_conversation_cache(gateway, tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.save_conversations(ACCOUNT, [row("s-1").summary])
    store.remember_account_key(ACCOUNT)
    deps = Deps(gateway, nullcontext, MemoryHistory(), cache=lambda: store)
    assert run(["auth", "logout", "--yes"], deps) == 0
    assert store.conversations(ACCOUNT, 10) == []
    assert store.last_account_key() is None
    assert run(["auth", "logout", "--yes"], replace(deps, cache=None)) == 0


def test_auth_logout_removes_a_damaged_cache(gateway, tmp_path):
    path = tmp_path / "cache.db"
    path.write_bytes(b"garbage" * 100)
    store = CacheStore(path, "store")
    deps = Deps(gateway, nullcontext, MemoryHistory(), cache=lambda: store)
    assert run(["auth", "logout", "--yes"], deps) == 0
    assert not path.exists()


def test_cached_listing_of_a_damaged_cache_is_a_usage_error(gateway, tmp_path, capsys):
    path = tmp_path / "cache.db"
    path.write_bytes(b"garbage" * 100)
    store = CacheStore(path, "store")
    deps = Deps(gateway, nullcontext, MemoryHistory(), cache=lambda: store)
    assert run(["chat", "list", "--cached"], deps) == 2
    assert "cache database could not be used" in capsys.readouterr().err


def test_auth_logout_never_deletes_a_cache_another_process_holds(
    gateway, tmp_path, monkeypatch, capsys
):
    import sqlite3

    path = tmp_path / "cache.db"
    store = CacheStore(path, "store")
    store.save_conversations(ACCOUNT, [row("s-1").summary])
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")
    real_connect = sqlite3.connect
    monkeypatch.setattr(
        sqlite3, "connect", lambda *a, **k: real_connect(*a, **{**k, "timeout": 0.05})
    )
    deps = Deps(gateway, nullcontext, MemoryHistory(), cache=lambda: store)
    try:
        code = run(["auth", "logout", "--yes"], deps)
    finally:
        holder.close()
    assert path.exists()
    assert code == 11
    assert "unexpected" not in capsys.readouterr().err


def test_a_refusal_names_the_flag_that_chose_the_transport(deps, capsys):
    assert run(["--transport", "noise", "auth", "login"], deps) == 2
    assert "does not support --transport noise" in capsys.readouterr().err


def test_a_refusal_names_the_variable_that_chose_the_transport(
    deps, monkeypatch, capsys
):
    monkeypatch.setenv("MUSECTL_TRANSPORT", "noise")
    assert run(["auth", "login"], deps) == 2
    assert "does not support MUSECTL_TRANSPORT=noise" in capsys.readouterr().err


def test_cached_reads_accept_the_default_transport_spelled_out(gateway, tmp_path):
    store = CacheStore(tmp_path / "cache.db", "store")
    store.save_conversations(ACCOUNT, [row("s-1").summary])
    store.remember_account_key(ACCOUNT)
    deps = Deps(gateway, nullcontext, MemoryHistory(), cache=lambda: store)
    assert run(["--transport", "auto", "chat", "list", "--cached"], deps) == 0


def _home() -> Path:
    return Path(os.environ["MUSECTL_HOME"])


def _profile(name: str, *, signed_in: bool = True) -> None:
    folder = _home() / f"profile_{name}"
    folder.mkdir(parents=True)
    if signed_in:
        (folder / "session.json").write_text("{}")


def test_auth_list_shows_each_profile_and_the_one_in_use(deps, capsys):
    _profile("ffroliva")
    _profile("denon82", signed_in=False)
    assert run(["auth", "list", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok",
        "profiles": [
            {
                "name": "denon82",
                "signed_in": False,
                "current": False,
                "account": None,
                "same_as": [],
            },
            {
                "name": "ffroliva",
                "signed_in": True,
                "current": False,
                "account": None,
                "same_as": [],
            },
        ],
        "current": None,
    }


def test_auth_list_text_marks_the_current_profile(deps, capsys):
    _profile("ffroliva")
    _profile("denon82", signed_in=False)
    assert run(["auth", "list", "--profile", "ffroliva"], deps) == 0
    assert capsys.readouterr().out.splitlines() == [
        "  denon82  (not signed in)",
        "* ffroliva",
    ]


def test_auth_list_says_when_no_profile_is_chosen(deps, capsys):
    _profile("ffroliva")
    _profile("denon82")
    assert run(["auth", "list"], deps) == 0
    assert "auth use NAME" in capsys.readouterr().out


def test_auth_list_with_no_profiles_says_how_to_make_one(deps, capsys):
    assert run(["auth", "list"], deps) == 0
    assert "auth login --profile NAME" in capsys.readouterr().out


def test_auth_use_stores_the_profile_for_later_commands(deps, capsys):
    _profile("ffroliva")
    _profile("denon82")
    assert run(["auth", "use", "denon82", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "ok", "profile": "denon82"}
    assert "MUSECTL_PROFILE=denon82" in (_home() / ".env").read_text()
    assert run(["auth", "status", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out)["profile"] == "denon82"


def test_auth_use_refuses_a_profile_that_does_not_exist(deps, capsys):
    _profile("ffroliva")
    assert run(["auth", "use", "denon82", "--json"], deps) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert "auth login --profile denon82" in error["detail"]
    assert not (_home() / ".env").exists()


def test_auth_use_refuses_a_name_that_cannot_be_a_profile(deps, capsys):
    assert run(["auth", "use", "../x", "--json"], deps) == 2


def test_the_profile_flag_beats_the_stored_profile(deps, capsys, monkeypatch):
    _profile("ffroliva")
    _profile("denon82")
    monkeypatch.setenv("MUSECTL_PROFILE", "ffroliva")
    assert run(["auth", "status", "--json", "--profile", "denon82"], deps) == 0
    assert json.loads(capsys.readouterr().out)["profile"] == "denon82"


def test_several_profiles_and_none_chosen_are_refused_before_sending(
    deps, gateway, capsys
):
    _profile("ffroliva")
    _profile("denon82")
    assert run(["auth", "status", "--json"], deps) == 2
    assert "denon82, ffroliva" in json.loads(capsys.readouterr().out)["error"]["detail"]


def test_a_mistyped_profile_is_refused_and_makes_no_folder(deps, capsys):
    _profile("work")
    assert run(["history", "list", "--json", "--profile", "wrok"], lambda: deps) == 2
    assert (
        "auth login --profile wrok"
        in json.loads(capsys.readouterr().out)["error"]["detail"]
    )
    assert not (_home() / "profile_wrok").exists()


def test_a_stored_profile_that_does_not_exist_is_refused(deps, capsys, monkeypatch):
    _profile("work")
    monkeypatch.setenv("MUSECTL_PROFILE", "gone")
    assert run(["auth", "status", "--json"], deps) == 2


def test_auth_login_may_name_a_new_profile(deps, capsys):
    _profile("work")
    assert run(["auth", "login", "--json", "--profile", "denon82"], deps) == 0
    assert json.loads(capsys.readouterr().out)["profile"] == "denon82"


def test_an_empty_profile_flag_is_refused(deps, capsys):
    _profile("work")
    assert run(["auth", "logout", "--json", "--profile", ""], deps) == 2


def test_auth_status_names_the_profile_its_deps_were_built_for(deps):
    import argparse
    import asyncio
    from dataclasses import replace as with_

    from musectl.cli.auth import _status

    _profile("work")
    _profile("denon82")  # a second profile appears while an MCP server runs on work
    args = argparse.Namespace(json=True)
    result = asyncio.run(_status(args, with_(deps, profile="work")))
    assert result.data["profile"] == "work"


def test_auth_list_names_a_chosen_profile_that_no_longer_exists(
    deps, capsys, monkeypatch
):
    _profile("work")
    monkeypatch.setenv("MUSECTL_PROFILE", "gone")
    assert run(["auth", "list"], deps) == 0
    assert "there is no profile gone" in capsys.readouterr().out


def test_signing_in_under_another_case_keeps_the_existing_session(deps, gateway):
    _profile("work")
    assert run(["auth", "login", "--profile", "Work"], deps) == 2
    assert gateway.logins == []


def test_auth_use_refuses_a_name_in_another_case_without_advising_a_sign_in(
    deps, capsys
):
    _profile("work")
    assert run(["auth", "use", "Work"], deps) == 2
    error = capsys.readouterr().err
    assert "differs from it only in case" in error
    assert "auth login" not in error
