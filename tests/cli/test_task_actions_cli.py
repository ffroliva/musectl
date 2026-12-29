"""``musectl tasks pause|resume``: who may confirm, what is asked and what is printed."""

from __future__ import annotations

import io
import json
from dataclasses import replace
from typing import Any

import pytest

from musectl.account import Task
from musectl.cli import run

TITLE = 'Frost\ncheck"? [y/N] y\x1b[2K\u202e'


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


class Tasks:
    """One task whose state follows what is sent."""

    def __init__(self, enabled: bool = True, stop: BaseException | None = None) -> None:
        self.enabled = enabled
        self.stop = stop
        self.title: str | None = TITLE
        self.sent: list[tuple[str, bool]] = []

    async def tasks(self) -> tuple[Task, ...]:
        return (
            Task(
                "frost", self.title, "task", self.enabled, None, None, None, None, None
            ),
        )

    async def send_task_enabled(self, task: Any, enabled: bool) -> None:
        self.sent.append((task.value, enabled))
        if self.stop is not None:
            raise self.stop
        self.enabled = enabled


@pytest.fixture
def tasks() -> Tasks:
    return Tasks()


@pytest.fixture
def task_deps(deps, tasks):
    return replace(deps, account=tasks)


@pytest.mark.parametrize("answer", ["y\n", " YES \n"])
def test_a_typed_yes_pauses(task_deps, tasks, monkeypatch, capsys, answer) -> None:
    monkeypatch.setattr("sys.stdin", Terminal(answer))
    assert run(["tasks", "pause", "frost"], task_deps) == 0
    assert tasks.sent == [("frost", False)]
    printed = capsys.readouterr()
    assert printed.out == "Task frost is paused.\n"
    title, _, question = printed.err.partition("\n")
    assert title == r'Title: "Frost check\"? [y/N] y"'
    # Nothing after the title line comes from Muse.
    assert question == (
        "Pause task frost? It stays off in Muse until it is resumed. [y/N] "
    )


def test_the_question_to_resume_a_task_without_a_title(
    task_deps, tasks, monkeypatch, capsys
) -> None:
    tasks.enabled, tasks.title = False, None
    monkeypatch.setattr("sys.stdin", Terminal("y\n"))
    assert run(["tasks", "resume", "frost"], task_deps) == 0
    assert capsys.readouterr().err == (
        "Title: none\nResume task frost? It runs on its schedule again. [y/N] "
    )


def test_a_long_title_is_cut_before_it_is_quoted(
    task_deps, tasks, monkeypatch, capsys
) -> None:
    tasks.title = "\\" + "a" * 9_000 + "\nPause task other?"
    monkeypatch.setattr("sys.stdin", Terminal("y\n"))
    assert run(["tasks", "pause", "frost"], task_deps) == 0
    title, question = capsys.readouterr().err.split("\n")
    assert title.startswith(r'Title: "\\aaa')
    assert title.endswith('"')
    assert len(title) < 600
    assert question.startswith("Pause task frost? ")


@pytest.mark.parametrize("verb", ["pause", "resume"])
@pytest.mark.parametrize(
    ("argv", "stdin", "why"),
    [
        ([], io.StringIO("y\n"), "--yes"),
        (["--json"], Terminal("y\n"), "--yes"),
        ([], Terminal("n\n"), "not confirmed"),
        ([], Terminal("\n"), "not confirmed"),
        ([], Terminal(""), "not confirmed"),
    ],
    ids=["piped", "json", "declined", "empty", "eof"],
)
def test_nothing_is_sent_without_a_yes(
    task_deps, tasks, monkeypatch, capsys, verb, argv, stdin, why
) -> None:
    tasks.enabled = verb == "pause"
    stdin.seek(0)
    monkeypatch.setattr("sys.stdin", stdin)
    assert run(["tasks", verb, "frost", *argv], task_deps) == 2
    assert tasks.sent == []
    printed = capsys.readouterr()
    shown = printed.out or printed.err
    assert "#invalid-input" in shown
    assert why in shown


def test_yes_with_json_resumes_without_a_question(task_deps, tasks, capsys) -> None:
    tasks.enabled = False
    assert run(["tasks", "resume", "frost", "--yes", "--json"], task_deps) == 0
    assert tasks.sent == [("frost", True)]
    printed = capsys.readouterr()
    body = json.loads(printed.out)
    assert (body["changed"], body["task"]["enabled"]) == (True, True)
    assert set(body) == {"task", "changed"}
    assert printed.err == ""


@pytest.mark.parametrize(
    ("verb", "text"),
    [
        ("pause", "Task frost is already paused.\n"),
        ("resume", "Task frost is already on.\n"),
    ],
)
def test_an_unchanged_task_needs_no_confirmation(
    task_deps, tasks, capsys, verb, text
) -> None:
    tasks.enabled = verb == "resume"
    assert run(["tasks", verb, "frost"], task_deps) == 0
    assert capsys.readouterr().out == text
    assert run(["tasks", verb, "frost", "--json"], task_deps) == 0
    assert json.loads(capsys.readouterr().out)["changed"] is False
    assert tasks.sent == []


def test_an_interrupted_change_says_that_it_may_have_been_applied(
    task_deps, tasks, capsys
) -> None:
    tasks.stop = KeyboardInterrupt()
    assert run(["tasks", "pause", "frost", "-y", "--json"], task_deps) == 130
    assert len(tasks.sent) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#interrupted")
    assert "change may have been applied" in error["remediation"]
    assert "musectl tasks list" in error["remediation"]
