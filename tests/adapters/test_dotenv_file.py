import os
import stat
import time
from pathlib import Path

import pytest

from musectl.adapters.dotenv_file import quote, read, write
from musectl.domain.problem import MuseProblem


def test_read_handles_comments_quotes_export_and_a_missing_file(tmp_path: Path) -> None:
    assert read(tmp_path / "none.env") == {}
    path = tmp_path / ".env"
    path.write_text(
        '# note\n\nA=1\nexport B = two # tail\nC=\'a b\'\nD="x\\"y"\nE=\nbad line\n'
        "f=lower\nA=last\n",
        encoding="utf-8",
    )
    assert read(path) == {
        "A": "last",
        "B": "two",
        "C": "a b",
        "D": 'x"y',
        "E": "",
        "F": "lower",
    }


def test_an_unterminated_quote_is_kept_as_written(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text('A=\'open\nB="x\\n"\n', encoding="utf-8")
    assert read(path) == {"A": "'open", "B": "x\\n"}


def test_read_does_not_expand_references(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("A=${HOME}\n", encoding="utf-8")
    assert read(path) == {"A": "${HOME}"}


@pytest.mark.parametrize(
    "value", ["plain", "with space", "it's", "back\\slash", "a#b", ""]
)
def test_quote_round_trips(tmp_path: Path, value: str) -> None:
    path = tmp_path / ".env"
    path.write_text(f"K={quote(value)}\n", encoding="utf-8")
    assert read(path) == {"K": value}


@pytest.mark.parametrize("value", ["a\nb", "a\rb", "a\0b", "${X}"])
def test_quote_refuses(value: str) -> None:
    with pytest.raises(ValueError):
        quote(value)


def test_an_unreadable_file_is_a_problem_naming_it(tmp_path: Path) -> None:
    bad = tmp_path / "bad.env"
    bad.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(MuseProblem, match="bad.env"):
        read(bad)
    (tmp_path / "adir").mkdir()
    with pytest.raises(MuseProblem, match="adir"):
        read(tmp_path / "adir")


def test_write_replaces_in_place_and_keeps_other_lines(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_bytes(b"# keep\r\nA=1\r\nK=old\r\nB=2\r\nk=dup\r\n")
    assert write(path, "K", "new value") is True
    assert path.read_bytes() == b"# keep\r\nA=1\r\nK='new value'\r\nB=2\r\n"


def test_write_appends_with_the_files_line_ending(tmp_path: Path) -> None:
    path = tmp_path / "sub" / ".env"
    assert write(path, "K", "v") is True
    assert path.read_text(encoding="utf-8") == "K=v\n"
    path.write_bytes(b"A=1\r\nB=2")
    write(path, "K", "v")
    assert path.read_bytes() == b"A=1\r\nB=2\r\nK=v\r\n"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not list(tmp_path.rglob("*.tmp"))


def test_write_none_removes_every_spelling_or_reports_nothing(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("A=1\nK=2\nk=3\n", encoding="utf-8")
    assert write(path, "K", None) is True
    assert path.read_text(encoding="utf-8") == "A=1\n"
    assert write(path, "K", None) is False
    assert write(tmp_path / "absent.env", "K", None) is False


def test_write_never_follows_a_symlink(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_text("A=1\n", encoding="utf-8")
    link = tmp_path / ".env"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks are not available")
    with pytest.raises(MuseProblem, match="symbolic link"):
        write(link, "K", "v")
    assert target.read_text(encoding="utf-8") == "A=1\n"


def test_a_failed_replace_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(MuseProblem, match="could not be written"):
        write(tmp_path / ".env", "K", "v")
    assert not list(tmp_path.glob("*.tmp"))


def test_the_local_file_is_dot_env_unless_one_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.adapters import dotenv_file as d

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MUSECTL_ENV_FILE", raising=False)
    d.use(None)
    assert (d.local_path(), d.is_explicit()) == (tmp_path / ".env", False)
    assert d.read_local() == {}  # the default file may be absent
    monkeypatch.setenv("MUSECTL_ENV_FILE", str(tmp_path / "env.txt"))
    assert (d.local_path(), d.is_explicit()) == (tmp_path / "env.txt", True)
    d.use(str(tmp_path / "flag.txt"))  # the flag beats the variable
    assert d.local_path() == tmp_path / "flag.txt"
    d.use(None)
    assert d.local_path() == tmp_path / "env.txt"


def test_a_named_file_that_is_missing_is_refused_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.adapters import dotenv_file as d

    monkeypatch.delenv("MUSECTL_ENV_FILE", raising=False)
    named = tmp_path / "gone.env"
    d.use(str(named))
    try:
        with pytest.raises(MuseProblem, match="gone.env") as raised:
            d.read_local()
        assert raised.value.problem.exit_code == 2
        named.write_text("A=1\n", encoding="utf-8")
        assert d.read_local() == {"A": "1"}
    finally:
        d.use(None)


def test_a_byte_order_mark_does_not_hide_the_first_key(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_bytes(b"\xef\xbb\xbfA=1\nB=2\n")
    assert read(path) == {"A": "1", "B": "2"}
    assert write(path, "A", "3") is True
    assert read(path) == {"A": "3", "B": "2"}
    assert path.read_text(encoding="utf-8").count("A=") == 1


def test_a_default_dot_env_that_is_a_directory_counts_as_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.adapters import dotenv_file as d

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MUSECTL_ENV_FILE", raising=False)
    d.use(None)
    (tmp_path / ".env").mkdir()
    assert d.read_local() == {}
    d.use(str(tmp_path / ".env"))  # named: still refused
    try:
        with pytest.raises(MuseProblem):
            d.read_local()
    finally:
        d.use(None)


def test_a_hostile_line_parses_in_linear_time(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    hostile = [
        "A=" + "x" * 100_000,
        " " * 100_000,
        "B=1" + " " * 100_000 + "z",
        "C=" + " " * 100_000,
    ]
    path.write_text("\n".join(hostile), encoding="utf-8")
    started = time.perf_counter()
    found = read(path)
    assert time.perf_counter() - started < 1
    assert found["B"] == "1" + " " * 100_000 + "z"
