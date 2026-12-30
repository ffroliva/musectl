from __future__ import annotations

import hashlib
import importlib
import os
import sys
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from musectl.domain.problem import MuseProblem


def test_installer_streams_verifies_and_removes_bad_downloads(
    monkeypatch, tmp_path
) -> None:
    from musectl.adapters import timings_model

    files = {"a": b"valid model", "b": b"other file"}
    monkeypatch.setattr(
        timings_model,
        "FILES",
        {
            name: (len(data), hashlib.sha256(data).hexdigest())
            for name, data in files.items()
        },
    )

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.rsplit("/", 1)[-1]
            body = files[name]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        timings_model.install(
            tmp_path / "model", f"http://127.0.0.1:{server.server_port}"
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert {
        path.name: path.read_bytes() for path in (tmp_path / "model").iterdir()
    } == files


def test_installer_removes_partial_file_after_bad_hash(monkeypatch, tmp_path) -> None:
    from musectl.adapters import timings_model

    monkeypatch.setattr(timings_model, "FILES", {"bad": (4, "0" * 64)})

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"wrong")

        def log_message(self, format, *args):
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        with pytest.raises(MuseProblem):
            timings_model.install(
                tmp_path / "model", f"http://127.0.0.1:{server.server_port}"
            )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
    assert list((tmp_path / "model").iterdir()) == []


def _pin(monkeypatch, files: dict[str, bytes]) -> None:
    from musectl.adapters import timings_model

    monkeypatch.setattr(
        timings_model,
        "FILES",
        {n: (len(d), hashlib.sha256(d).hexdigest()) for n, d in files.items()},
    )


@pytest.mark.parametrize(
    "present",
    [{}, {"a": b"1234"}, {"a": b"1234", "b": b"12"}],
    ids=["empty", "one-missing", "one-short"],
)
def test_a_partial_model_is_refused_before_sending(
    monkeypatch, tmp_path, present
) -> None:
    from musectl.adapters.word_aligner import FasterWhisperAligner
    from musectl.domain.problem import NotSent

    _pin(monkeypatch, {"a": b"1234", "b": b"5678"})
    monkeypatch.setitem(sys.modules, "faster_whisper", ModuleType("faster_whisper"))
    for name, data in present.items():
        (tmp_path / name).write_bytes(data)
    aligner = FasterWhisperAligner(tmp_path)
    with pytest.raises(NotSent) as exc:
        aligner.check()
    assert exc.value.problem.type.endswith("#timings-unavailable")


@pytest.mark.parametrize("error", [ImportError("gone"), OSError("no DLL")])
def test_a_library_that_does_not_load_is_timings_unavailable(
    monkeypatch, tmp_path, error
) -> None:
    from musectl.adapters.word_aligner import FasterWhisperAligner
    from musectl.domain.problem import NotSent

    _pin(monkeypatch, {"a": b"1234"})
    (tmp_path / "a").write_bytes(b"1234")

    def fail(name: str):
        raise error

    monkeypatch.setattr(importlib, "import_module", fail)
    aligner = FasterWhisperAligner(tmp_path)
    with pytest.raises(NotSent) as exc:
        aligner.check()
    assert exc.value.problem.type.endswith("#timings-unavailable")


def test_timings_model_says_what_it_downloads_and_not_twice(
    monkeypatch, tmp_path, capsys
) -> None:
    from musectl import configurator
    from musectl.adapters import timings_model
    from musectl.cli import run

    files = {"a": b"x" * 2_000_000}
    _pin(monkeypatch, files)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    downloads = []

    def install(target, base_url="") -> None:
        downloads.append(target)
        target.mkdir(parents=True, exist_ok=True)
        (target / "a").write_bytes(files["a"])

    monkeypatch.setattr(timings_model, "install", install)
    assert run(["voice", "timings-model"], lambda: pytest.fail("offline")) == 0
    first = capsys.readouterr()
    assert "2 MB" in first.err
    assert f"huggingface.co/{timings_model.REPOSITORY}" in first.err
    assert run(["voice", "timings-model"], lambda: pytest.fail("offline")) == 0
    second = capsys.readouterr()
    assert "already installed" in second.out
    assert second.err == ""
    assert downloads == [configurator.home() / "timings-model"]


def test_timings_model_with_json_keeps_stderr_empty(
    monkeypatch, tmp_path, capsys
) -> None:
    from musectl.adapters import timings_model
    from musectl.cli import run

    _pin(monkeypatch, {"a": b"1"})
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    monkeypatch.setattr(timings_model, "install", lambda target: None)
    assert run(["voice", "timings-model", "--json"], lambda: pytest.fail("no")) == 0
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("error", [OSError("reset"), KeyboardInterrupt()])
def test_an_interrupted_download_leaves_no_file(monkeypatch, tmp_path, error) -> None:
    from musectl.adapters import timings_model

    _pin(monkeypatch, {"a": b"1234"})

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(timings_model, "urlopen", fail)
    expected = KeyboardInterrupt if isinstance(error, KeyboardInterrupt) else Exception
    with pytest.raises(expected) as exc:
        timings_model.install(tmp_path / "model")
    assert list((tmp_path / "model").iterdir()) == []
    if isinstance(error, OSError):
        assert exc.value.problem.type.endswith("#timings-model-download")  # type: ignore[attr-defined]


def test_the_installed_model_reads_audio(tmp_path) -> None:
    """Needs the extra and a folder with the pinned model, named by the variable."""
    from musectl.adapters.word_aligner import FasterWhisperAligner
    from musectl.domain.problem import MuseProblem

    aligner = FasterWhisperAligner(
        Path(os.environ.get("MUSECTL_TEST_TIMINGS_MODEL") or tmp_path / "absent")
    )
    try:
        aligner.check()
    except MuseProblem as exc:
        pytest.skip(exc.problem.detail)
    audio = tmp_path / "silence.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16000)
        stream.writeframes(b"\0\0" * 16000)
    duration, language, words = aligner.align(audio)
    assert duration == 1000
    assert language
    assert all(end >= start >= 0 for _, start, end in words)


def test_the_adapter_runs_the_model_from_disk_only(monkeypatch, tmp_path) -> None:
    from musectl.adapters.word_aligner import FasterWhisperAligner

    _pin(monkeypatch, {"a": b"1"})
    (tmp_path / "a").write_bytes(b"1")
    calls: list[object] = []

    class Model:
        def __init__(self, path, **options) -> None:
            calls.append((path, options))

        def transcribe(self, audio, **options):
            calls.append((audio, options))
            word = SimpleNamespace(word=" hi", start=0.1, end=0.2)
            segments = [SimpleNamespace(words=[word]), SimpleNamespace(words=None)]
            return iter(segments), SimpleNamespace(duration=1.2345, language="en")

    module = ModuleType("faster_whisper")
    module.WhisperModel = Model  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", module)

    result = FasterWhisperAligner(tmp_path).align(Path("a.mp3"))

    assert result == (1234, "en", [(" hi", 0.1, 0.2)])
    assert calls == [
        (str(tmp_path), {"local_files_only": True, "device": "cpu"}),
        ("a.mp3", {"word_timestamps": True}),
    ]
