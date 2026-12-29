"""``TEXT`` and ``--text-file`` of ``chat send`` and ``voice tts``."""

import io
import json
import sys

import pytest

from musectl.cli import run

CHAT = ["chat", "send", "--json"]
SPEECH = ["voice", "tts", "--voice", "Helio", "--json"]
both = pytest.mark.parametrize("command", [CHAT, SPEECH], ids=["chat", "voice"])


def _pipe(monkeypatch, content: bytes, *, terminal: bool = False) -> io.BytesIO:
    # A legacy code page, as on Windows: the text is UTF-8 whatever this says.
    raw = io.BytesIO(content)
    stdin = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(stdin, "isatty", lambda: terminal, raising=False)
    monkeypatch.setattr(sys, "stdin", stdin)
    return raw


def _sent(command, deps, gateway) -> str:
    if command is CHAT:
        return gateway.messages[0].text
    return deps.history.runs(10, False)[0].prompt


def _refused(argv, deps, gateway, capsys) -> str:
    assert run(argv, deps) == 2
    assert gateway.messages == gateway.turns == []
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#invalid-input")
    return error["detail"]


@both
@pytest.mark.parametrize("source", ["file", "stdin"])
@pytest.mark.parametrize(
    "content",
    [
        b"Caf\xc3\xa9 au lait.\nTwo lines.",
        b"Caf\xc3\xa9 au lait.\r\nTwo lines.\r\n",
        b"\xef\xbb\xbfCaf\xc3\xa9 au lait.\nTwo lines.\n",
        b"Caf\xc3\xa9 au lait.\rTwo lines.\r",
    ],
    ids=["plain", "crlf", "bom", "cr"],
)
def test_a_file_or_piped_text_is_the_same_as_typed_text(
    command, source, content, deps, gateway, capsys, tmp_path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "prompt.txt"
    path.write_bytes(content)
    _pipe(monkeypatch, content)
    name = str(path) if source == "file" else "-"

    code = run([*command, "--text-file", name], deps)

    assert code == 0, capsys.readouterr().out
    assert _sent(command, deps, gateway) == "Café au lait.\nTwo lines."


def test_a_file_named_dash_is_read_by_its_path(
    deps, gateway, tmp_path, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "-").write_text("From the file.", encoding="utf-8")
    _pipe(monkeypatch, b"From the pipe.")
    assert run([*CHAT, "--text-file", "./-"], deps) == 0
    assert gateway.messages[0].text == "From the file."


@both
@pytest.mark.parametrize("extra", [[], ["Hello.", "--text-file", "-"]])
def test_no_text_or_two_texts_are_refused(
    command, extra, deps, gateway, capsys, monkeypatch
) -> None:
    piped = _pipe(monkeypatch, b"Hello.")
    detail = _refused([*command, *extra], deps, gateway, capsys)
    assert detail == "provide exactly one of TEXT or --text-file"
    assert piped.tell() == 0


@both
def test_a_terminal_on_standard_input_is_refused(
    command, deps, gateway, capsys, monkeypatch
) -> None:
    piped = _pipe(monkeypatch, b"Hello.", terminal=True)
    detail = _refused([*command, "--text-file", "-"], deps, gateway, capsys)
    assert "standard input is a terminal" in detail
    assert piped.tell() == 0


@both
@pytest.mark.parametrize("source", ["file", "stdin", "missing"])
def test_unreadable_text_is_refused(
    command, source, deps, gateway, capsys, tmp_path, monkeypatch
) -> None:
    path = tmp_path / "prompt.txt"
    if source == "file":
        path.write_bytes(b"\xff")
    _pipe(monkeypatch, b"\xff")
    name = "-" if source == "stdin" else str(path)
    detail = _refused([*command, "--text-file", name], deps, gateway, capsys)
    assert detail == "text file is unreadable or is not UTF-8"


@pytest.mark.parametrize("content", [b"", b"\n", b"fish &amp; chips"])
def test_piped_chat_text_meets_the_checks_of_typed_text(
    content, deps, gateway, capsys, monkeypatch
) -> None:
    _pipe(monkeypatch, content)
    detail = _refused([*CHAT, "--text-file", "-"], deps, gateway, capsys)
    assert detail.startswith("message ")


def test_chat_text_may_follow_the_options(deps, gateway) -> None:
    assert run(["chat", "send", "--chat", "new", "Hi"], deps) == 0
    assert gateway.messages[0].text == "Hi"
