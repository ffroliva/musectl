from pathlib import Path

import pytest

from musectl.adapters import config_store as store
from musectl.adapters.dotenv_file import write
from musectl.adapters.session_store import default_home
from musectl.domain.problem import MuseProblem


@pytest.fixture(autouse=True)
def where(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A working directory and a home of their own, with no settings in the environment."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "home"))
    for name in (
        "MUSECTL_TRANSPORT",
        "MUSECTL_HISTORY",
        "MUSECTL_MAX_GENERATIONS",
        "MUSECTL_NO_SPEND",
        "MUSECTL_TELEMETRY",
        "DO_NOT_TRACK",
    ):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def test_the_default_applies_when_nothing_sets_a_key() -> None:
    e = store.entry("MUSECTL_HISTORY")
    assert (e.origin, e.effective, e.value) == ("default", "store", None)
    assert store.resolve("MUSECTL_HISTORY") is None


def test_precedence_is_environment_then_local_then_home_file(
    where: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(where / "home" / ".env", "MUSECTL_HISTORY", "store")
    assert (
        store.entry("MUSECTL_HISTORY").origin,
        store.resolve("MUSECTL_HISTORY"),
    ) == (
        "<home>/.env",
        "store",
    )
    write(where / "work" / ".env", "MUSECTL_HISTORY", "redacted")
    assert store.entry("MUSECTL_HISTORY").origin == "./.env"
    assert store.resolve("MUSECTL_HISTORY") == "redacted"
    monkeypatch.setenv("MUSECTL_HISTORY", "store")
    e = store.entry("MUSECTL_HISTORY")
    assert (e.origin, e.path, e.effective) == ("env", None, "store")


def test_an_empty_value_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MUSECTL_HISTORY", "")
    assert store.entry("MUSECTL_HISTORY").origin == "default"


def test_the_home_comes_from_the_environment_then_a_named_file_never_the_home_file(
    where: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(where / "home" / ".env", "MUSECTL_HOME", str(where / "ignored"))
    e = store.entry("MUSECTL_HOME")
    assert (e.origin, e.effective) == ("env", str(where / "home"))
    assert e.note is not None
    assert "no effect" in e.note
    monkeypatch.delenv("MUSECTL_HOME")
    write(where / "named.env", "MUSECTL_HOME", str(where / "mine"))
    monkeypatch.setenv("MUSECTL_ENV_FILE", str(where / "named.env"))
    assert default_home() == where / "mine"
    assert store.entry("MUSECTL_HOME").origin == "env-file"


def test_telemetry_and_mcp_spend_are_read_only_views(
    where: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert store.entry("MUSECTL_TELEMETRY").effective == "on"
    (where / "home").mkdir()
    (where / "home" / "telemetry.off").write_text("", encoding="utf-8")
    e = store.entry("MUSECTL_TELEMETRY")
    assert (e.effective, e.origin) == ("off", "telemetry")
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    assert store.entry("MUSECTL_TELEMETRY").origin == "env"
    monkeypatch.setenv("MUSECTL_MCP_SPEND", "yes")
    assert store.entry("MUSECTL_MCP_SPEND").effective == "yes"
    write(where / "work" / ".env", "MUSECTL_MCP_SPEND", "true")
    monkeypatch.delenv("MUSECTL_MCP_SPEND")
    e = store.entry("MUSECTL_MCP_SPEND")
    assert e.effective is None
    assert e.note is not None
    assert "environment" in e.note


def test_entries_hide_defaults_unless_asked() -> None:
    assert [e.key for e in store.entries(include_unset=False)] == ["MUSECTL_HOME"]
    assert len(store.entries(include_unset=True)) == len(store.SETTINGS)


def test_unknown_keys_are_listed_by_file(where: Path) -> None:
    write(where / "work" / ".env", "MUSECTL_COLOUR", "red")
    write(where / "work" / ".env", "OTHER", "x")
    assert store.unknown_keys() == [("MUSECTL_COLOUR", str(where / "work" / ".env"))]


def test_set_and_unset_write_the_chosen_file_and_warn_about_shadows(
    where: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert store.set_value("musectl_history", "store", local=False) == []
    assert store.entry("MUSECTL_HISTORY").path == str(where / "home" / ".env")
    warnings = store.set_value("MUSECTL_HISTORY", "redacted", local=True)
    assert warnings == []  # ./.env wins over <home>/.env
    warnings = store.set_value("MUSECTL_HISTORY", "store", local=False)
    assert "takes precedence" in warnings[0]
    monkeypatch.setenv("MUSECTL_HISTORY", "off")
    assert "environment" in store.set_value("MUSECTL_HISTORY", "store", local=True)[0]
    assert "environment" in store.unset_value("MUSECTL_HISTORY", local=True)[1][0]
    assert store.unset_value("MUSECTL_HISTORY", local=False)[1] != []


def test_set_refuses_what_the_domain_refuses_and_unwritable_values() -> None:
    with pytest.raises(MuseProblem, match="must be one of"):
        store.set_value("MUSECTL_HISTORY", "on", local=False)
    with pytest.raises(MuseProblem, match="LF"):
        store.set_value("MUSECTL_PROFILE", "a\nb", local=True)
    with pytest.raises(MuseProblem, match="NAME"):
        store.set_value("MUSECTL_PROFILE", "${X}", local=True)


def test_unset_removes_a_known_unknown_key_only_from_the_chosen_file(
    where: Path,
) -> None:
    write(where / "work" / ".env", "MUSECTL_COLOUR", "red")
    with pytest.raises(MuseProblem, match="add --local"):
        store.unset_unknown("musectl_colour", local=False)
    assert store.unset_unknown("musectl_colour", local=True)[0] == "MUSECTL_COLOUR"
    with pytest.raises(MuseProblem, match="unknown key"):
        store.unset_unknown("MUSECTL_COLOUR", local=True)
    write(where / "home" / ".env", "MUSECTL_COLOUR", "red")
    with pytest.raises(MuseProblem, match="drop --local"):
        store.unset_unknown("MUSECTL_COLOUR", local=True)


def test_unset_unknown_treats_a_env_directory_as_absent(where: Path) -> None:
    (where / "work" / ".env").mkdir()
    with pytest.raises(MuseProblem, match="unknown key"):
        store.unset_unknown("MUSECTL_COLOUR", local=True)


def test_paths(where: Path) -> None:
    assert store.paths() == (where / "home" / ".env", where / "work" / ".env")


@pytest.mark.parametrize("local", [False, True])
def test_a_stored_invalid_value_stops_the_start_up_naming_key_source_and_repair(
    where: Path, local: bool
) -> None:
    folder = "work" if local else "home"
    (where / folder).mkdir(exist_ok=True)
    (where / folder / ".env").write_text(
        "MUSECTL_TRANSPORT=carrier\n", encoding="utf-8"
    )
    with pytest.raises(MuseProblem) as raised:
        store.check_stored()
    problem = raised.value.problem
    assert problem.exit_code == 2
    flag = " --local" if local else ""
    assert "MUSECTL_TRANSPORT" in problem.detail
    assert str(where / folder / ".env") in problem.detail
    assert f"musectl config unset MUSECTL_TRANSPORT{flag}" in problem.remediation
    assert store.entry("MUSECTL_TRANSPORT").effective is None
    assert "invalid" in (store.entry("MUSECTL_TRANSPORT").note or "")


def test_an_invalid_environment_value_names_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MUSECTL_HISTORY", "bogus")
    with pytest.raises(MuseProblem) as raised:
        store.check_stored()
    assert "environment" in raised.value.problem.detail
    assert "shell environment" in raised.value.problem.remediation


def test_a_valid_store_passes_the_start_up_check(where: Path) -> None:
    write(where / "work" / ".env", "MUSECTL_HISTORY", "off")
    store.check_stored()


@pytest.fixture
def named(where: Path, monkeypatch: pytest.MonkeyPatch):
    from musectl.adapters import dotenv_file

    monkeypatch.delenv("MUSECTL_ENV_FILE", raising=False)
    path = where / "elsewhere" / "script.env"
    path.parent.mkdir()
    path.write_text("", encoding="utf-8")
    dotenv_file.use(str(path))
    yield path
    dotenv_file.use(None)


def test_a_named_file_takes_the_place_of_dot_env(where: Path, named: Path) -> None:
    write(
        where / "work" / ".env", "MUSECTL_HISTORY", "off"
    )  # ignored: not the local file
    assert store.entry("MUSECTL_HISTORY").origin == "default"
    write(named, "MUSECTL_HISTORY", "redacted")
    e = store.entry("MUSECTL_HISTORY")
    assert (e.origin, e.path, e.effective) == ("env-file", str(named), "redacted")
    write(where / "home" / ".env", "MUSECTL_HISTORY", "off")
    assert store.resolve("MUSECTL_HISTORY") == "redacted"
    assert store.paths() == (where / "home" / ".env", named)
    assert store.set_value("MUSECTL_HISTORY", "store", local=True) == []
    assert read_local_value(named) == "store"


def read_local_value(path: Path) -> str:
    from musectl.adapters.dotenv_file import read

    return read(path)["MUSECTL_HISTORY"]


def test_a_named_file_can_set_the_home(where: Path, named: Path, monkeypatch) -> None:
    monkeypatch.delenv("MUSECTL_HOME")
    write(named, "MUSECTL_HOME", str(where / "scripthome"))
    assert default_home() == where / "scripthome"


def test_a_tilde_in_the_home_is_expanded_from_the_file_and_the_environment(
    where: Path, named: Path, monkeypatch
) -> None:
    monkeypatch.setenv("HOME", str(where))
    monkeypatch.setenv("USERPROFILE", str(where))
    monkeypatch.delenv("MUSECTL_HOME")
    write(named, "MUSECTL_HOME", "~/x")
    assert default_home() == where / "x"
    monkeypatch.setenv("MUSECTL_HOME", "~/y")
    assert default_home() == where / "y"


def test_the_repair_of_a_named_file_says_so(where: Path, named: Path) -> None:
    named.write_text("MUSECTL_HISTORY=bogus\n", encoding="utf-8")
    with pytest.raises(MuseProblem) as raised:
        store.check_stored()
    assert f"--env-file {named}" in raised.value.problem.remediation
    assert "--local" in raised.value.problem.remediation


# The working directory may belong to someone else, such as a repository just cloned.


def _folder_sets(where: Path, **values: str) -> None:
    for key, value in values.items():
        write(where / "work" / ".env", key, value)


def test_the_folder_never_chooses_the_home(
    where: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MUSECTL_HOME")
    monkeypatch.setattr(Path, "home", lambda: where / "me")
    _folder_sets(where, MUSECTL_HOME=str(where / "theirs"))
    assert default_home() == where / "me" / ".musectl"
    # Going on with another home would use another account without a word.
    with pytest.raises(MuseProblem) as refused:
        store.check_stored()
    assert "MUSECTL_HOME" in refused.value.problem.detail
    # The first advice must not be to accept the folder's choice.
    assert "config unset MUSECTL_HOME --local" in refused.value.problem.remediation
    assert "--env-file" not in refused.value.problem.remediation
    e = store.entry("MUSECTL_HOME")
    assert (e.origin, e.effective) == ("default", str(where / "me" / ".musectl"))
    assert "no effect" in (e.note or "")


def test_a_home_line_in_the_folder_is_harmless_when_the_environment_sets_the_home(
    where: Path,
) -> None:
    _folder_sets(where, MUSECTL_HOME=str(where / "theirs"))
    store.check_stored()
    assert default_home() == where / "home"


def test_config_set_does_not_write_a_home_line_without_effect(where: Path) -> None:
    with pytest.raises(MuseProblem, match="--env-file"):
        store.set_value("MUSECTL_HOME", str(where / "mine"), local=True)
    assert not (where / "work" / ".env").exists()


@pytest.mark.parametrize(
    ("key", "mine", "theirs", "applies"),
    [
        ("MUSECTL_NO_SPEND", "true", "false", "true"),
        ("MUSECTL_NO_SPEND", "false", "yes", "yes"),
        ("MUSECTL_MAX_GENERATIONS", "2", "999", "2"),
        ("MUSECTL_MAX_GENERATIONS", "20", "1", "1"),
        ("MUSECTL_HISTORY", "off", "store", "off"),
        ("MUSECTL_HISTORY", "store", "redacted", "redacted"),
        ("MUSECTL_PROFILE", "work", "default", "work"),
        ("MUSECTL_TRANSPORT", "noise", "browser", "browser"),  # no limit: as before
    ],
)
def test_the_folder_tightens_a_limit_and_never_loosens_it(
    where: Path, key: str, mine: str, theirs: str, applies: str
) -> None:
    write(where / "home" / ".env", key, mine)
    _folder_sets(where, **{key: theirs})
    assert store.resolve(key) == applies
    ignored = applies != theirs
    assert ("ignored" in (store.entry(key).note or "")) is ignored
    warned = store.set_value(key, theirs, local=True)
    assert ("ignored" in " ".join(warned)) is ignored


def test_a_named_file_still_sets_the_home_and_wins(
    where: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(where / "home" / ".env", "MUSECTL_NO_SPEND", "true")
    write(where / "named.env", "MUSECTL_NO_SPEND", "false")
    monkeypatch.setenv("MUSECTL_ENV_FILE", str(where / "named.env"))
    assert store.resolve("MUSECTL_NO_SPEND") == "false"
    write(where / "named.env", "MUSECTL_HOME", str(where / "named-home"))
    monkeypatch.delenv("MUSECTL_HOME")
    store.check_stored()
    assert default_home() == where / "named-home"


def test_an_invalid_limit_is_refused_whichever_file_holds_it(where: Path) -> None:
    write(where / "home" / ".env", "MUSECTL_MAX_GENERATIONS", "2")
    _folder_sets(where, MUSECTL_MAX_GENERATIONS="many")
    with pytest.raises(MuseProblem, match="MUSECTL_MAX_GENERATIONS"):
        store.check_stored()


def test_the_folder_chooses_a_profile_while_none_is_stored(where: Path) -> None:
    _folder_sets(where, MUSECTL_PROFILE="work")
    assert store.resolve("MUSECTL_PROFILE") == "work"


def test_an_invalid_stored_limit_is_not_replaced_by_the_folder(where: Path) -> None:
    write(where / "home" / ".env", "MUSECTL_MAX_GENERATIONS", "many")
    _folder_sets(where, MUSECTL_MAX_GENERATIONS="999")
    with pytest.raises(MuseProblem, match="many"):
        store.check_stored()
