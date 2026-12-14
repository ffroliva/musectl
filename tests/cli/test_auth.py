import json

import pytest

from musectl.cli import run
from musectl.domain.problem import NO_CHAT_DETAIL


def test_auth_login_calls_gateway_with_five_minute_timeout(deps, gateway):
    assert run(["auth", "login"], deps) == 0
    assert gateway.logins == [300.0]


def test_auth_login_supports_json(deps, capsys):
    assert run(["auth", "login", "--json"], deps) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "ok",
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
    assert json.loads(capsys.readouterr().out) == {"status": "ok", "logged_in": True}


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

    assert run(["auth", "logout", "--json"], deps) == 0
    output = capsys.readouterr().out
    assert json.loads(output) == {"status": "ok", "removed": removed}


def test_auth_logout_explains_muse_session_is_not_revoked(deps, capsys):
    assert run(["auth", "logout"], deps) == 0
    assert "not revoked" in capsys.readouterr().out.lower()


def test_auth_logout_keeps_history(deps, capsys):
    from musectl.domain.history import RunOutcome, RunStart
    from musectl.domain.media import MediaKind

    run_start = RunStart("voice tts", MediaKind.AUDIO, "prompt", "cli")
    run_id = deps.history.start(run_start)
    deps.history.finish(
        run_id,
        RunOutcome(
            "ok", None, None, "x.mp3", "mp3", 1, None, None, None, 1.0, None, None
        ),
    )
    assert run(["auth", "logout"], deps) == 0
    assert len(deps.history.runs(20, False)) == 1
    capsys.readouterr()


def test_auth_requires_a_subcommand(deps):
    with pytest.raises(SystemExit) as exc:
        run(["auth"], deps)

    assert exc.value.code == 2
