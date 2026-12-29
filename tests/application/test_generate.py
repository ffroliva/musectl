import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest

from musectl.adapters.history_sqlite import SqliteHistory
from musectl.adapters.output import FileOutput
from musectl.application.generate import Artifact, generate
from musectl.application.ports import History, MuseGateway, UsagePort
from musectl.domain.conversation import ChatChoice, ConversationId
from musectl.domain.generation_record import generation_record
from musectl.domain.guards import SpendGuard
from musectl.domain.history import OutcomeStatus, PromptPolicy, RunOutcome, RunStart
from musectl.domain.inspect import Info
from musectl.domain.media import Generated, MediaKind, Turn
from musectl.domain.problem import (
    LimitRefused,
    MuseProblem,
    NotSent,
    capture_failed,
    invalid_input,
    quota_exhausted,
    usage_unavailable,
)
from musectl.domain.usage import Usage
from tests.conftest import SAMPLE_MP3, FakeGateway
from tests.memory_history import MemoryHistory


def test_generate_saves_audio(tmp_path: Path, gateway) -> None:
    artifact = asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
        )
    )
    assert artifact.path.read_bytes() == gateway.media
    assert artifact == Artifact(artifact.path, "mp3", len(gateway.media), None)


def test_generate_reports_the_side_chat_the_turn_went_to(
    tmp_path: Path, gateway
) -> None:
    gateway.chat = ConversationId("side-1")
    artifact = asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900, chat=ChatChoice.NEW),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
        )
    )
    assert gateway.turns[0].chat is ChatChoice.NEW
    assert artifact.chat == ConversationId("side-1")


def test_run_recorded_ok_with_path(tmp_path: Path, gateway) -> None:
    from tests.memory_history import MemoryHistory

    history = MemoryHistory()
    artifact = asyncio.run(
        generate(
            Turn("private prompt", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
            history=history,
            run=RunStart("voice tts", MediaKind.AUDIO, "private prompt", "cli"),
        )
    )
    [record] = history.runs(20, False)
    assert record.status == "ok"
    assert record.path == str(artifact.path)


def test_failed_run_recorded_with_problem_type(tmp_path: Path, gateway) -> None:
    from tests.memory_history import MemoryHistory

    history = MemoryHistory()
    gateway.error = MuseProblem(invalid_input("bad").problem)
    coro = generate(
        Turn("prompt", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
        history=history,
        run=RunStart("voice tts", MediaKind.AUDIO, "prompt", "cli"),
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coro)
    [record] = history.runs(20, True)
    assert record.problem_type == exc.value.problem.type.rsplit("#", 1)[-1]


@pytest.mark.parametrize("stop", [KeyboardInterrupt, asyncio.CancelledError])
def test_interrupted_send_closes_its_run_as_interrupted(
    tmp_path: Path, gateway, stop: type[BaseException]
) -> None:
    from tests.memory_history import MemoryHistory

    history = MemoryHistory()
    gateway.error = stop()
    coro = generate(
        Turn("prompt", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
        history=history,
        run=RunStart("voice tts", MediaKind.AUDIO, "prompt", "cli"),
    )
    with pytest.raises(stop):
        asyncio.run(coro)
    [record] = history.runs(20, True)
    assert (record.status, record.problem_type) == ("interrupted", "interrupted")


def test_history_write_failure_refuses_before_send(
    tmp_path: Path, gateway, capsys
) -> None:
    import sqlite3

    from tests.memory_history import MemoryHistory

    class BrokenHistory(MemoryHistory):
        def start(self, run):
            raise sqlite3.OperationalError("private prompt leaked")

        def finish(self, run_id, outcome):
            raise sqlite3.OperationalError("private prompt leaked")

    with pytest.raises(NotSent) as exc:
        asyncio.run(
            generate(
                Turn("prompt", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=BrokenHistory(),
                run=RunStart("voice tts", MediaKind.AUDIO, "prompt", "cli"),
            )
        )
    assert exc.value.problem.exit_code == 2
    # Generation over Noise refuses `off`, so the advice names its condition.
    assert "off with `--transport browser`" in exc.value.problem.remediation
    assert gateway.turns == []
    assert not list(tmp_path.iterdir())
    assert capsys.readouterr().err == ""


def test_history_finish_failure_warns_once(tmp_path: Path, gateway, capsys) -> None:
    import sqlite3

    from tests.memory_history import MemoryHistory

    class UnfinishedHistory(MemoryHistory):
        def finish(self, run_id, outcome):
            raise sqlite3.OperationalError("private prompt leaked")

    artifact = asyncio.run(
        generate(
            Turn("prompt", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
            history=UnfinishedHistory(),
            run=RunStart("voice tts", MediaKind.AUDIO, "prompt", "cli"),
        )
    )
    assert artifact.path.is_file()
    assert capsys.readouterr().err == "could not write run history\n"


def test_cost_reads_usage_before_and_after(tmp_path: Path, gateway) -> None:
    usage = Usage("plan", 20, datetime.now(UTC), "ok", None, None, None)
    readings = iter([usage, Usage("plan", 23, usage.resets_at, "ok", None, None, None)])

    async def read_usage():
        return next(readings)

    gateway.read_usage = read_usage
    artifact = asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
            cost=True,
        )
    )
    assert artifact.usage_before == 20
    assert artifact.usage_after == 23


def test_zero_point_cost_is_valid(tmp_path: Path, gateway) -> None:
    usage = Usage("plan", 20, datetime.now(UTC), "ok", None, None, None)
    readings = iter([usage, usage])

    async def read_usage():
        return next(readings)

    gateway.read_usage = read_usage
    artifact = asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
            cost=True,
        )
    )
    assert artifact.usage_before == artifact.usage_after == 20


def test_failed_first_read_sends_no_prompt(tmp_path: Path, gateway) -> None:
    gateway.error = RuntimeError("usage unavailable")
    coro = generate(
        Turn("hello", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
        cost=True,
    )
    with pytest.raises(RuntimeError, match="usage unavailable"):
        asyncio.run(coro)
    assert gateway.turns == []


def test_cost_skips_second_usage_read_for_network_failure(
    tmp_path: Path, gateway
) -> None:
    from musectl.domain.problem import network

    usage = Usage("plan", 20, datetime.now(UTC), "ok", None, None, None)
    reads = 0

    async def read_usage():
        nonlocal reads
        reads += 1
        return usage

    async def fail_generate(turn):
        raise network("offline")

    gateway.read_usage = read_usage
    gateway.generate = fail_generate
    coro = generate(
        Turn("hello", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
        cost=True,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coro)
    assert exc.value.problem.type.endswith("#network")
    assert reads == 1


def test_failed_second_read_keeps_file_and_exit_0(
    deps, gateway, capsys, tmp_path, monkeypatch
) -> None:
    class Reader:
        def __init__(self):
            self.calls = 0

        async def read_usage(self):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("read failed")
            return Usage("plan", 20, datetime.now(UTC), "ok", None, None, None)

        async def generate(self, turn):
            return Generated(gateway.media)

    reader = Reader()
    from musectl.cli import Deps

    assert (
        __import__("musectl.cli", fromlist=["run"]).run(
            [
                "voice",
                "tts",
                "hi",
                "--voice",
                "Helio",
                "--out-dir",
                str(tmp_path),
                "--json",
                "--cost",
            ],
            Deps(cast("MuseGateway", reader), deps.lock, deps.history),
        )
        == 0
    )
    import json

    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["usage_after_percent"] is None
    assert len(list(tmp_path.glob("*.mp3"))) == 1
    assert reader.calls == 2
    assert captured.err.count("\n") == 1


def test_keyboard_interrupt_during_second_read_keeps_saved_path(
    deps, gateway, capsys, tmp_path
) -> None:
    class Reader:
        calls = 0

        async def read_usage(self):
            self.calls += 1
            if self.calls == 2:
                raise KeyboardInterrupt
            return Usage("plan", 20, datetime.now(UTC), "ok", None, None, None)

        async def generate(self, turn):
            return Generated(gateway.media)

    from musectl.cli import Deps, run

    assert (
        run(
            [
                "voice",
                "tts",
                "hi",
                "--voice",
                "Helio",
                "--out-dir",
                str(tmp_path),
                "--cost",
            ],
            Deps(cast("MuseGateway", Reader()), deps.lock, deps.history),
        )
        == 0
    )
    out = capsys.readouterr().out
    assert str(tmp_path) in out
    assert "Usage before: 20%; after: unknown" in out


@pytest.mark.parametrize(
    "command", [["voice", "tts", "hi", "--voice", "Helio"], ["image", "t2i", "hi"]]
)
def test_an_unread_second_usage_prints_unknown_never_none(
    command, deps, capsys, tmp_path
) -> None:
    class Reader:
        calls = 0

        async def read_usage(self):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("no reading")
            return Usage("plan", 20, datetime.now(UTC), "ok", None, None, None)

        async def generate(self, turn):
            return Generated(b"unrecognised bytes")

    from musectl.cli import Deps, run

    argv = [*command, "--out-dir", str(tmp_path), "--cost"]
    assert run(argv, Deps(cast("MuseGateway", Reader()), deps.lock, deps.history)) == 43
    error = capsys.readouterr().err
    assert "usage before: 20%, after: unknown" in error
    assert "None" not in error


def test_generate_mismatch_saves_then_errors(tmp_path: Path, gateway) -> None:
    gateway.media = b"unknown"
    coroutine = generate(
        Turn("hello", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.type.endswith("#output-mismatch")
    assert (tmp_path / "clip.bin").exists()


def test_a_mismatch_in_a_side_chat_names_that_chat(tmp_path: Path, gateway) -> None:
    gateway.media, gateway.chat = b"unknown", ConversationId("side-1")
    coroutine = generate(
        Turn("hello", MediaKind.AUDIO, 900, chat=ChatChoice.NEW),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.detail.endswith("; the prompt went to side chat side-1")


def test_a_file_that_cannot_be_written_names_the_side_chat(
    tmp_path: Path, gateway
) -> None:
    class Unwritable(FileOutput):
        def write(self, data: bytes, extension: str) -> Path:
            raise capture_failed("could not write the file; the result is in the chat")

    gateway.chat = ConversationId("side-1")
    coroutine = generate(
        Turn("hello", MediaKind.AUDIO, 900, chat=ChatChoice.NEW),
        gateway=gateway,
        output=Unwritable(None, tmp_path, "clip"),
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.detail.endswith("; the prompt went to side chat side-1")


def test_mismatch_history_records_written_file(tmp_path: Path, gateway) -> None:
    from tests.memory_history import MemoryHistory

    history = MemoryHistory()
    gateway.media = b"unknown"
    coro = generate(
        Turn("hello", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
        history=history,
        run=RunStart("voice tts", MediaKind.AUDIO, "hello", "cli"),
    )
    with pytest.raises(MuseProblem):
        asyncio.run(coro)
    [record] = history.runs(1, True)
    assert record.path == str(tmp_path / "clip.bin")
    assert record.format is None
    assert record.bytes == len(gateway.media)


def test_nothing_sent_failure_skips_second_usage_read(tmp_path: Path, gateway) -> None:
    calls = 0

    async def read_usage():
        nonlocal calls
        calls += 1
        return Usage("plan", 20, datetime.now(UTC), "ok", None, None, None)

    gateway.read_usage = read_usage
    gateway.error = MuseProblem(invalid_input("bad").problem)
    coro = generate(
        Turn("hello", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
        cost=True,
    )
    with pytest.raises(MuseProblem):
        asyncio.run(coro)
    assert calls == 1


def test_history_starts_after_output_check_inside_lock(tmp_path: Path, gateway) -> None:
    from tests.memory_history import MemoryHistory

    events = []
    real_output = FileOutput(None, tmp_path, "clip")

    class Output:
        def check(self):
            events.append("check")
            real_output.check()

        def write(self, data, extension):
            return real_output.write(data, extension)

        def suffix_mismatch(self, extension):
            return real_output.suffix_mismatch(extension)

    class Lock:
        def __enter__(self):
            events.append("lock")

        def __exit__(self, *args):
            return False

    class History(MemoryHistory):
        def start(self, run):
            events.append("start")
            return super().start(run)

    asyncio.run(
        generate(
            Turn("hello", MediaKind.AUDIO, 900),
            gateway=gateway,
            output=Output(),
            lock=Lock,
            history=History(),
            run=RunStart("voice tts", MediaKind.AUDIO, "hello", "cli"),
        )
    )
    assert events == ["check", "lock", "start"]


def test_generate_rejects_suffix_mismatch(tmp_path: Path, gateway) -> None:
    output = FileOutput(tmp_path / "wrong.wav", None, "clip")
    coroutine = generate(
        Turn("hello", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=output,
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.type.endswith("#output-mismatch")
    assert (tmp_path / "wrong.mp3").exists()


def test_audio_other_than_mp3_is_a_mismatch_without_a_suffix(
    tmp_path: Path, gateway
) -> None:
    gateway.media = b"OggS-not-mp3"
    coroutine = generate(
        Turn("hello", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.type.endswith("#output-mismatch")
    assert (tmp_path / "clip.ogg").read_bytes() == b"OggS-not-mp3"


def test_output_check_prevents_gateway_call(tmp_path: Path, gateway) -> None:
    existing = tmp_path / "exists.mp3"
    existing.write_bytes(b"x")
    coroutine = generate(
        Turn("hello", MediaKind.AUDIO, 900),
        gateway=gateway,
        output=FileOutput(existing, None, "clip"),
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert gateway.turns == []


def png(width: int, height: int) -> bytes:
    size = width.to_bytes(4, "big") + height.to_bytes(4, "big")
    ihdr = b"\x00\x00\x00\rIHDR" + size + bytes(9)
    iend = b"\x00\x00\x00\x00IEND\xaeB`\x82"
    return b"\x89PNG\r\n\x1a\n" + ihdr + iend


def jpeg(width: int, height: int) -> bytes:
    return (
        b"\xff\xd8\xff\xc0\x00\x11\x08"
        + height.to_bytes(2, "big")
        + width.to_bytes(2, "big")
        + bytes(10)
        + b"\xff\xd9"
    )


def test_jpeg_result_saved_as_jpg(tmp_path: Path, gateway) -> None:
    gateway.media = jpeg(640, 360)
    artifact = run_generate(tmp_path, gateway, MediaKind.IMAGE)
    assert artifact.path == tmp_path / "clip.jpg"
    assert artifact.path.read_bytes() == gateway.media


def test_jpeg_suffixless_out_file_gets_jpg_suffix(tmp_path: Path, gateway) -> None:
    gateway.media = jpeg(640, 360)
    output = FileOutput(tmp_path / "portrait", None, "clip")
    artifact = asyncio.run(
        generate(
            Turn("hello", MediaKind.IMAGE, 600),
            gateway=gateway,
            output=output,
            lock=nullcontext,
        )
    )
    assert artifact.path == tmp_path / "portrait.jpg"


def test_jpeg_format_accepts_jpeg_suffix(tmp_path: Path, gateway) -> None:
    gateway.media = jpeg(640, 360)
    output = FileOutput(tmp_path / "portrait.jpeg", None, "clip")
    artifact = asyncio.run(
        generate(
            Turn("hello", MediaKind.IMAGE, 600),
            gateway=gateway,
            output=output,
            lock=nullcontext,
        )
    )
    assert artifact.path == tmp_path / "portrait.jpeg"


def test_mismatch_names_the_fallback_file_that_was_written(
    tmp_path: Path, gateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.adapters import output as output_module

    gateway.media = png(1021, 1000)
    (tmp_path / "clip.png").mkdir()
    real_create = output_module._create

    def create(path: Path, data: bytes) -> Path:
        if path.name == "clip.png":
            raise IsADirectoryError()
        return real_create(path, data)

    monkeypatch.setattr(output_module, "_create", create)
    with pytest.raises(MuseProblem) as exc:
        run_generate(tmp_path, gateway, MediaKind.IMAGE, "1:1")
    assert exc.value.problem.type.endswith("#output-mismatch")
    saved = exc.value.problem.detail.split("saved file: ", 1)[1]
    assert Path(saved).is_file()


def test_unknown_bytes_never_take_requested_suffix(tmp_path: Path, gateway) -> None:
    gateway.media = b"junk"
    output = FileOutput(tmp_path / "x.webp", None, "clip")
    coroutine = generate(
        Turn("hello", MediaKind.IMAGE, 600),
        gateway=gateway,
        output=output,
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.type.endswith("#output-mismatch")
    assert "x.bin" in exc.value.problem.detail
    assert (tmp_path / "x.bin").read_bytes() == b"junk"
    assert not (tmp_path / "x.webp").exists()


def test_jpeg_under_webp_out_file(tmp_path: Path, gateway) -> None:
    gateway.media = jpeg(640, 360)
    output = FileOutput(tmp_path / "x.webp", None, "clip")
    coroutine = generate(
        Turn("hello", MediaKind.IMAGE, 600),
        gateway=gateway,
        output=output,
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.type.endswith("#output-mismatch")
    assert "x.jpg" in exc.value.problem.detail
    assert (tmp_path / "x.jpg").read_bytes() == gateway.media
    assert not (tmp_path / "x.webp").exists()


def box(kind: bytes, body: bytes) -> bytes:
    return (len(body) + 8).to_bytes(4, "big") + kind + body


def mp4(width: int, height: int) -> bytes:
    size = (width << 16).to_bytes(4, "big") + (height << 16).to_bytes(4, "big")
    trak = box(b"trak", box(b"tkhd", bytes(76) + size))
    return box(b"ftyp", b"isom") + box(b"moov", trak)


def run_generate(
    tmp_path: Path, gateway, kind: MediaKind, aspect: str | None = None, **kwargs
):
    return asyncio.run(
        generate(
            Turn("hello", kind, 600),
            gateway=gateway,
            output=FileOutput(None, tmp_path, "clip"),
            lock=nullcontext,
            aspect=aspect,
            **kwargs,
        )
    )


@pytest.mark.parametrize(
    ("kind", "data", "format"),
    [(MediaKind.IMAGE, png(16, 9), "png"), (MediaKind.VIDEO, mp4(16, 9), "mp4")],
)
def test_images_and_videos_are_named_by_their_bytes(
    kind, data, format, tmp_path: Path, gateway
) -> None:
    gateway.media = data
    artifact = run_generate(tmp_path, gateway, kind, "16:9")
    info = Info(format, 16, 9, None)
    assert artifact == Artifact(tmp_path / f"clip.{format}", format, len(data), info)
    assert artifact.path.read_bytes() == data


@pytest.mark.parametrize(
    ("kind", "data"),
    [(MediaKind.IMAGE, mp4(16, 9)), (MediaKind.VIDEO, png(16, 9))],
)
def test_the_wrong_kind_of_media_is_saved_then_refused(
    kind, data, tmp_path: Path, gateway
) -> None:
    gateway.media = data
    with pytest.raises(MuseProblem) as exc:
        run_generate(tmp_path, gateway, kind)
    assert exc.value.problem.type.endswith("#output-mismatch")
    assert (tmp_path / "clip.bin").read_bytes() == data


@pytest.mark.parametrize(("width", "height"), [(1020, 1000), (980, 1000)])
def test_an_aspect_up_to_two_percent_off_is_accepted(
    width, height, tmp_path: Path, gateway
) -> None:
    gateway.media = png(width, height)
    assert run_generate(tmp_path, gateway, MediaKind.IMAGE, "1:1").path.exists()


@pytest.mark.parametrize(("width", "height"), [(1021, 1000), (979, 1000)])
def test_an_aspect_over_two_percent_off_is_saved_then_refused(
    width, height, tmp_path: Path, gateway
) -> None:
    gateway.media = png(width, height)
    with pytest.raises(MuseProblem) as exc:
        run_generate(tmp_path, gateway, MediaKind.IMAGE, "1:1")
    assert exc.value.problem.type.endswith("#output-mismatch")
    assert "1:1" in exc.value.problem.detail
    assert f"{width}x{height}" in exc.value.problem.detail
    assert (tmp_path / "clip.png").exists()


@pytest.mark.parametrize(
    "aspect", ["", "wide", "16", "16:9:4", "16:x", "0:9", "9:0", "-1:1"]
)
def test_an_unreadable_aspect_sends_nothing(aspect, tmp_path: Path, gateway) -> None:
    gateway.media = png(16, 9)
    with pytest.raises(MuseProblem) as exc:
        run_generate(tmp_path, gateway, MediaKind.IMAGE, aspect)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert gateway.turns == []
    assert list(tmp_path.iterdir()) == []


def test_an_aspect_in_non_ascii_digits_is_refused(tmp_path: Path, gateway) -> None:
    coroutine = generate(
        Turn("x", MediaKind.IMAGE, 600),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
        aspect="1\u0666:9",
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coroutine)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert gateway.turns == []


@pytest.mark.parametrize("stop", [KeyboardInterrupt, RuntimeError])
def test_a_run_that_stops_unplanned_keeps_a_valid_record_with_its_chat(
    tmp_path: Path, gateway, stop: type[BaseException]
) -> None:
    from tests.domain.test_generation_record import VALIDATOR
    from tests.memory_history import MemoryHistory

    history = MemoryHistory()
    gateway.error = stop("https://muse.ai/private")
    with pytest.raises(stop):
        asyncio.run(
            generate(
                Turn("p", MediaKind.AUDIO, 900, chat=ConversationId("side-7")),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=history,
                run=RunStart("voice tts", MediaKind.AUDIO, "p", "cli"),
            )
        )
    [run] = history.runs(20, True)
    assert run.conversation == "side-7"
    assert run.detail in (None, "RuntimeError")  # never the message: it can hold a URL
    VALIDATOR.validate(generation_record(run))


USED_UP = Usage("plan", 100, datetime(2026, 6, 1, tzinfo=UTC), "NONE", None, None, None)
ROOM = Usage(
    "plan", 40, datetime(2026, 6, 1, tzinfo=UTC), "SUFFICIENT", None, None, None
)
RUN = RunStart("voice tts", MediaKind.AUDIO, "hello", "cli")


def _generate_with_usage(tmp_path, gateway, reading, *, cost=False, history=None):
    """Run once; the number of usage readings, and the problem if there was one."""
    readings = []

    async def read_usage():
        readings.append(1)
        if isinstance(reading, BaseException):
            raise reading
        return reading

    gateway.read_usage = read_usage
    problem = None
    try:
        asyncio.run(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                cost=cost,
                history=history,
                run=RUN,
            )
        )
    except MuseProblem as exc:
        problem = exc
    return len(readings), problem


def _record(
    history: History,
    run: RunStart,
    status: OutcomeStatus = "ok",
    problem_type: str | None = None,
) -> None:
    history.finish(
        history.start(run),
        RunOutcome(
            status,
            problem_type,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            1,
            None,
            None,
        ),
    )


def _history_ending_with(problem_type: str | None) -> MemoryHistory:
    history = MemoryHistory()
    _record(history, RUN, "fail" if problem_type else "ok", problem_type)
    return history


@pytest.mark.parametrize("cost", [True, False])
def test_a_used_up_quota_refuses_the_run_before_it_is_sent(
    tmp_path: Path, gateway, cost: bool
) -> None:
    history = _history_ending_with(None if cost else "quota-exhausted")
    count, problem = _generate_with_usage(
        tmp_path, gateway, USED_UP, cost=cost, history=history
    )
    assert problem is not None
    assert problem.problem.type.endswith("#quota-exhausted")
    assert not problem.problem.retryable
    assert "2026-06-01" in problem.problem.detail
    assert "nothing was sent" in problem.problem.detail
    assert isinstance(problem, NotSent)
    assert (count, gateway.turns) == (1, [])
    assert len(history.runs(10, False)) == 1


@pytest.mark.parametrize(
    "reading", [ROOM, usage_unavailable("no reading"), TimeoutError(), ValueError()]
)
def test_after_a_limit_a_run_goes_out_unless_the_quota_is_proven_used_up(
    tmp_path: Path, gateway, reading
) -> None:
    history = _history_ending_with("quota-exhausted")
    count, problem = _generate_with_usage(tmp_path, gateway, reading, history=history)
    assert problem is None
    assert (count, len(gateway.turns)) == (1, 1)
    assert history.runs(1, False)[0].usage_before is None


@pytest.mark.parametrize("last", [None, "no-media"])
def test_without_a_sign_of_a_limit_no_usage_is_read(
    tmp_path: Path, gateway, last: str | None
) -> None:
    history = _history_ending_with(last)
    count, problem = _generate_with_usage(tmp_path, gateway, USED_UP, history=history)
    assert (count, problem, len(gateway.turns)) == (0, None, 1)


def test_a_run_cancelled_while_the_usage_is_read_is_never_sent(
    tmp_path: Path, gateway
) -> None:
    async def scenario() -> None:
        reading = asyncio.Event()

        async def read_usage() -> Usage:
            reading.set()
            try:
                await asyncio.sleep(60)
            finally:  # the browser's cleanup fails and hides the cancellation
                raise RuntimeError("the browser is gone")

        gateway.read_usage = read_usage
        run = asyncio.ensure_future(
            generate(
                Turn("hello", MediaKind.AUDIO, 900),
                gateway=gateway,
                output=FileOutput(None, tmp_path, "clip"),
                lock=nullcontext,
                history=_history_ending_with("quota-exhausted"),
                run=RUN,
            )
        )
        await reading.wait()
        run.cancel()
        await run

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(scenario())
    assert gateway.turns == []


def _webp(width: int, height: int) -> bytes:
    body = (
        bytes(4)
        + (width - 1).to_bytes(3, "little")
        + (height - 1).to_bytes(3, "little")
    )
    payload = b"WEBP" + b"VP8X" + len(body).to_bytes(4, "little") + body
    return b"RIFF" + len(payload).to_bytes(4, "little") + payload


@pytest.mark.parametrize(
    ("kind", "data", "expected_format", "expected_ext"),
    [
        (MediaKind.IMAGE, png(640, 360)[:-1], "png", "png"),
        (MediaKind.IMAGE, jpeg(640, 360)[:-2], "jpeg", "jpg"),
        (MediaKind.IMAGE, _webp(640, 360)[:-1], "webp", "webp"),
        (MediaKind.AUDIO, SAMPLE_MP3[:-1], "mp3", "mp3"),
        (MediaKind.VIDEO, mp4(16, 9)[:-1], "mp4", "mp4"),
    ],
    ids=["png", "jpeg", "webp", "mp3", "mp4"],
)
def test_cut_media_keeps_format_and_extension_and_ends_as_output_mismatch(
    kind: MediaKind,
    data: bytes,
    expected_format: str,
    expected_ext: str,
    tmp_path: Path,
    gateway,
) -> None:
    history = MemoryHistory()
    gateway.media = data
    coro = generate(
        Turn("hello", kind, 600),
        gateway=gateway,
        output=FileOutput(None, tmp_path, "clip"),
        lock=nullcontext,
        history=history,
        run=RunStart("image t2i", kind, "hello", "cli"),
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coro)
    assert exc.value.problem.type.endswith("#output-mismatch")
    saved = tmp_path / f"clip.{expected_ext}"
    assert saved.read_bytes() == data
    assert not (tmp_path / "clip.bin").exists()
    assert "incomplete" in exc.value.problem.detail
    assert str(saved) in exc.value.problem.detail
    [record] = history.runs(1, True)
    assert record.format == expected_format
    assert record.path == str(saved)


def test_cut_image_with_other_requested_suffix_uses_detected_extension(
    tmp_path: Path, gateway
) -> None:
    gateway.media = png(640, 360)[:-1]
    coro = generate(
        Turn("hello", MediaKind.IMAGE, 600),
        gateway=gateway,
        output=FileOutput(tmp_path / "x.webp", None, "clip"),
        lock=nullcontext,
    )
    with pytest.raises(MuseProblem) as exc:
        asyncio.run(coro)
    assert exc.value.problem.type.endswith("#output-mismatch")
    assert (tmp_path / "x.png").read_bytes() == gateway.media
    assert not (tmp_path / "x.bin").exists()
    assert not (tmp_path / "x.webp").exists()


VIDEO_RUN = RunStart("video t2v", MediaKind.VIDEO, "hello", "cli")
IMAGE_RUN = RunStart("image t2i", MediaKind.IMAGE, "a fox", "cli")


RUNS = {run.kind: run for run in (RUN, IMAGE_RUN, VIDEO_RUN)}
MEDIA = {
    MediaKind.AUDIO: SAMPLE_MP3,
    MediaKind.IMAGE: png(16, 9),
    MediaKind.VIDEO: mp4(16, 9) + box(b"mdat", b"frame"),
}


NAMES = {
    MediaKind.AUDIO: "speech",
    MediaKind.IMAGE: "image",
    MediaKind.VIDEO: "video",
}


@pytest.fixture(params=MediaKind)
def kind(request: pytest.FixtureRequest) -> MediaKind:
    return request.param


@pytest.fixture
def direct_run(tmp_path: Path, gateway: FakeGateway, kind: MediaKind):
    """Expose only the generator on the existing recording gateway."""
    gateway.media = MEDIA[kind]
    port = SimpleNamespace(generate=gateway.generate)
    assert not isinstance(port, UsagePort)
    return partial(run_generate, tmp_path, port, kind, run=RUNS[kind])


@pytest.mark.parametrize(
    "case", ["full", "before", "inside", "empty", "partial-header"]
)
def test_direct_video_checks_media_before_writing(case: str, gateway: FakeGateway):
    clip = (
        Path(__file__).parents[2] / "docs/assets/clips/paper-lantern.mp4"
    ).read_bytes()
    header = clip[: clip.index(b"mdat") - 4]
    gateway.media = {
        "full": clip,
        "before": header,
        "inside": clip[:-1],
        "empty": header + box(b"mdat", b""),
        "partial-header": clip + b"\x00\x00\x00\x08fre",
    }[case]
    output = Mock()
    output.write.return_value = Path("clip.mp4")
    output.suffix_mismatch.return_value = False
    run = generate(
        Turn("hello", MediaKind.VIDEO, 600),
        gateway=Mock(spec_set=["generate"], generate=gateway.generate),
        output=output,
        lock=nullcontext,
        history=MemoryHistory(),
        run=VIDEO_RUN,
    )
    if case == "full":
        asyncio.run(run)
        output.write.assert_called_once_with(clip, "mp4")
    else:
        with pytest.raises(MuseProblem) as error:
            asyncio.run(run)
        assert error.value.problem.type.endswith("#capture-failed")
        assert not isinstance(error.value, NotSent)
        output.write.assert_not_called()
    assert len(gateway.turns) == 1


@pytest.mark.parametrize("policy", ["store", "redacted"])
def test_direct_run_with_empty_history(direct_run, gateway, kind, policy: PromptPolicy):
    history = MemoryHistory(policy)
    artifact = direct_run(history=history)
    assert artifact.path.read_bytes() == gateway.media
    assert artifact.usage_before is None
    assert artifact.usage_after is None
    assert len(gateway.turns) == 1
    [saved] = history.runs(10, False)
    assert saved.status == "ok"
    assert saved.command == RUNS[kind].command


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_direct_run_waits_for_a_success_of_its_kind_after_a_limit(
    tmp_path: Path, direct_run, gateway, kind: MediaKind, backend: str
) -> None:
    history = (
        SqliteHistory(tmp_path / "history.db", "store")
        if backend == "sqlite"
        else MemoryHistory()
    )
    own = RUNS[kind]
    others = [run for run in RUNS.values() if run is not own]
    _record(history, others[0], "fail", quota_exhausted.slug)
    _record(history, own, "fail", "generation-timeout")
    _record(history, own, "interrupted", "interrupted")
    history.start(own)
    for other in others:
        _record(history, other)
    before = history.runs(20, False)

    with pytest.raises(NotSent) as exc:
        direct_run(history=history)
    problem = exc.value.problem
    assert problem.type.endswith("#quota-exhausted")
    assert problem.exit_code == 47
    assert not problem.retryable
    assert "unknown" in problem.detail.lower()
    assert "nothing was sent" in problem.detail.lower()
    assert "browser" in problem.remediation.lower()
    assert "same profile" in problem.remediation.lower()
    assert "chromium" in problem.remediation.lower()
    assert "--repeat" in problem.remediation
    assert NAMES[kind] in problem.detail
    assert NAMES[kind] in problem.remediation
    assert gateway.turns == []
    assert exc.value.run is None
    assert history.runs(20, False) == before

    _record(history, own)
    assert direct_run(history=history).path.is_file()
    assert len(gateway.turns) == 1


def test_repeat_cannot_bypass_a_recorded_limit(direct_run, gateway):
    history = MemoryHistory()
    _record(history, VIDEO_RUN, "fail", quota_exhausted.slug)
    guard = SpendGuard(repeat=True)
    with pytest.raises(NotSent) as exc:
        direct_run(history=history, guard=guard)
    assert exc.value.problem.type.endswith("#quota-exhausted")
    assert gateway.turns == []
    assert len(history.runs(10, False)) == 1


def test_direct_run_persists_and_honours_a_new_limit(
    direct_run, gateway, kind: MediaKind
) -> None:
    history = MemoryHistory()
    _record(history, RUNS[kind])
    gateway.error = quota_exhausted("weekly video limit reached")
    with pytest.raises(MuseProblem) as first:
        direct_run(history=history)
    assert first.value.problem.type.endswith("#quota-exhausted")
    assert len(gateway.turns) == 1
    assert history.runs(1, False)[0].problem_type == quota_exhausted.slug

    gateway.error = None
    with pytest.raises(NotSent) as second:
        direct_run(history=history)
    assert second.value.problem.type.endswith("#quota-exhausted")
    assert len(gateway.turns) == 1
    assert len(history.runs(10, False)) == 2


@pytest.mark.parametrize(
    ("policy", "with_run", "cost"),
    [
        (None, True, False),
        ("store", False, False),
        ("off", True, False),
        ("store", True, True),
    ],
    ids=["no-history", "no-run", "off", "cost"],
)
def test_direct_run_refuses_missing_history_or_cost(
    direct_run,
    gateway,
    kind: MediaKind,
    policy: PromptPolicy | None,
    with_run: bool,
    cost: bool,
) -> None:
    history = MemoryHistory(policy) if policy else None
    with pytest.raises(NotSent) as exc:
        direct_run(history=history, run=RUNS[kind] if with_run else None, cost=cost)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert exc.value.problem.exit_code == 2
    assert isinstance(exc.value, LimitRefused) is not cost
    assert gateway.turns == []
    if history is not None:
        assert history.runs(10, False) == []


@pytest.mark.parametrize("policy", ["off", "store"])
def test_direct_run_refuses_disabled_or_corrupt_sqlite(
    tmp_path: Path, direct_run, gateway, policy: PromptPolicy
) -> None:
    path = tmp_path / "history.db"
    if policy == "store":
        path.write_text("not sqlite")
    history = SqliteHistory(path, policy)
    with pytest.raises(NotSent) as exc:
        direct_run(history=history)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert exc.value.problem.exit_code == 2
    assert gateway.turns == []
    if policy == "store":
        assert "could not be read" in exc.value.problem.detail
        assert str(tmp_path) not in exc.value.problem.detail
    else:
        assert not path.exists()


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (asyncio.CancelledError(), asyncio.CancelledError),
        (capture_failed("download failed"), MuseProblem),
        (RuntimeError("transport broke"), RuntimeError),
        (None, MuseProblem),
    ],
    ids=["cancelled", "capture", "transport", "invalid-mp4"],
)
@pytest.mark.parametrize("kind", [MediaKind.VIDEO])
def test_direct_video_failure_closes_one_run_without_usage_or_fallback(
    tmp_path: Path,
    direct_run,
    gateway,
    error: BaseException | None,
    expected: type[BaseException],
) -> None:
    history = MemoryHistory()
    gateway.error = error
    if error is None:
        gateway.media = b"not-an-mp4"
    with pytest.raises(expected) as exc:
        direct_run(history=history)
    assert len(gateway.turns) == 1
    [record] = history.runs(10, True)
    if error is None:
        assert isinstance(exc.value, MuseProblem)
        assert exc.value.problem.type.endswith("#capture-failed")
        assert record.problem_type == "capture-failed"
        assert record.path is None
        assert not list(tmp_path.iterdir())
    if expected is asyncio.CancelledError:
        assert record.status == "interrupted"
        assert record.problem_type == "interrupted"
    else:
        assert record.status == "fail"
    assert record.usage_before is None
    assert record.usage_after is None


def test_usage_capable_video_port_keeps_existing_usage_flow(
    tmp_path: Path, gateway: FakeGateway
) -> None:
    assert isinstance(gateway, UsagePort)
    history = MemoryHistory()
    _record(history, IMAGE_RUN, "fail", quota_exhausted.slug)
    gateway.media = mp4(16, 9)
    read_usage = AsyncMock(return_value=ROOM)
    gateway.read_usage = read_usage
    artifact = run_generate(
        tmp_path, gateway, MediaKind.VIDEO, history=history, run=VIDEO_RUN
    )
    read_usage.assert_awaited_once_with()
    assert len(gateway.turns) == 1
    assert artifact.path.is_file()
