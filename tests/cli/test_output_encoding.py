"""The encoding of standard output and standard error."""

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest

from musectl.cli import run

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="elsewhere the locale of the user is the choice"
)

NAME = "\N{HEADPHONE} 日本"
# The two streams as a Windows machine with a Western European code page opens them.
CHILD = """
import sys
for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="cp1252")
from musectl.cli import main
sys.exit(main())
"""


@pytest.fixture(autouse=True)
def _no_chosen_encoding(monkeypatch):
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)
    monkeypatch.delenv("PYTHONUTF8", raising=False)


@pytest.mark.parametrize(
    ("stream", "argv", "code"),
    [("stdout", ["config", "path"], 0), ("stderr", ["config", NAME], 2)],
)
@pytest.mark.parametrize(
    ("chosen", "shown"),
    [({}, NAME.encode()), ({"PYTHONIOENCODING": "cp1252"}, b"? ??")],
    ids=["default", "chosen"],
)
def test_a_real_pipe_gets_utf_8_unless_an_encoding_is_chosen(
    stream, argv, code, chosen, shown, tmp_path: Path
) -> None:
    done = subprocess.run(
        [sys.executable, "-c", CHILD, *argv],
        capture_output=True,
        check=False,
        env={**os.environ, "MUSECTL_HOME": str(tmp_path / NAME), **chosen},
        timeout=60,
    )
    written = getattr(done, stream)
    assert done.returncode == code, done.stderr
    assert shown in written
    assert not written.startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize(
    ("chosen", "terminal", "encoding"),
    [
        ({}, False, "utf-8"),
        ({"PYTHONIOENCODING": ":strict"}, False, "utf-8"),  # names no encoding
        ({"PYTHONIOENCODING": "cp1252:strict"}, False, "cp1252"),
        ({"PYTHONUTF8": "0"}, False, "cp1252"),
        ({}, True, "cp1252"),
    ],
    ids=["pipe", "errors-only", "io-encoding", "utf8-mode", "terminal"],
)
def test_a_saved_path_is_printed_in_the_encoding_of_the_stream(
    chosen, terminal, encoding, deps, tmp_path, monkeypatch
) -> None:
    for name, value in chosen.items():
        monkeypatch.setenv(name, value)
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="")
    monkeypatch.setattr(out, "isatty", lambda: terminal, raising=False)
    monkeypatch.setattr(sys, "stdout", out)
    target = tmp_path / NAME / "clip.mp3"
    argv = ["voice", "tts", "Hello.", "--voice", "Helio", "--out-file", str(target)]

    assert run(argv, deps) == 0

    out.flush()
    printed = out.buffer.getvalue()  # type: ignore[attr-defined]
    assert str(target).encode(encoding, errors="replace") in printed
    assert target.is_file()
