"""The home page's run history samples match what `musectl history` really prints."""

from __future__ import annotations

import html
import json
import re
import shlex
from pathlib import Path

import pytest

from musectl.adapters.history_sqlite import SqliteHistory
from musectl.adapters.session_store import default_home
from musectl.cli import run
from musectl.configurator import default_deps
from musectl.domain.history import RunOutcome, RunStart
from musectl.domain.media import MediaKind

HOME = Path(__file__).resolve().parents[2] / "website" / "overrides" / "main.html"


def panels() -> dict[str, tuple[str, str]]:
    """Each sample as name -> (command, output) as the page shows them."""
    found = re.findall(
        r'data-nb-history-panel="(\w+)".*?<code class="nb-cmd-code">(.*?)</code>'
        r".*?<pre[^>]*>(.*?)</pre>",
        HOME.read_text(encoding="utf-8"),
        re.DOTALL,
    )
    return {name: (html.unescape(cmd), html.unescape(out)) for name, cmd, out in found}


def seed() -> None:
    history = SqliteHistory(default_home() / "history.db", "store")
    rows: list[tuple[RunStart, RunOutcome]] = [
        (
            RunStart(
                "video t2v",
                MediaKind.VIDEO,
                "Waves rolling onto a pebble beach at sunset",
                "cli",
            ),
            RunOutcome(
                "fail",
                "timeout",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                600.0,
                None,
                None,
            ),
        ),
        (
            RunStart(
                "image t2i", MediaKind.IMAGE, "A paper boat on still water", "cli"
            ),
            RunOutcome(
                "ok",
                None,
                None,
                "boat.webp",
                "webp",
                184320,
                1024,
                1024,
                None,
                52.6,
                None,
                None,
            ),
        ),
        (
            RunStart(
                "voice tts",
                MediaKind.AUDIO,
                "The harbour lights came on one after another.",
                "cli",
            ),
            RunOutcome(
                "ok",
                None,
                None,
                "lights.mp3",
                "mp3",
                61484,
                None,
                None,
                3.8,
                41.2,
                None,
                None,
            ),
        ),
    ]
    for start, outcome in rows:
        history.finish(history.start(start), outcome)


def printed(command: str, capsys: pytest.CaptureFixture[str]) -> str:
    argv = shlex.split(command)
    assert argv[:2] == ["musectl", "history"]
    assert run(argv[1:], default_deps) == 0
    return capsys.readouterr().out.strip()


def test_history_samples_match_the_commands(capsys: pytest.CaptureFixture[str]) -> None:
    seed()
    shown = panels()
    assert sorted(shown) == ["all", "failed", "json"]

    for name in ("all", "failed"):
        command, output = shown[name]
        assert output.strip() == printed(command, capsys)

    command, output = shown["json"]
    real = json.loads(printed(command, capsys))["runs"]
    sample = json.loads(output)["runs"]
    assert [list(row) for row in sample] == [list(row) for row in real]
    clocks = {"started_at", "finished_at"}
    assert [{k: v for k, v in r.items() if k not in clocks} for r in sample] == [
        {k: v for k, v in r.items() if k not in clocks} for r in real
    ]
