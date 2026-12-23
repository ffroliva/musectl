import json

import pytest

from musectl.adapters import docs_pages
from musectl.cli import run
from musectl.domain.problem import ALL_KINDS


@pytest.fixture
def pages(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    (docs / "okf").mkdir(parents=True)
    files = {
        "usage.md": "# Usage\n\n```\nmm credits\n```\n\n| a |\n\nHow to run it.\n"
        "Pick an aspect ratio for video.\n",
        "USER_GUIDE.md": "# Guide\n\n> A walk through.\n\nStart here.\n",
        "user-keys.md": "# Keys\n",
        "okf/deep.md": "Not a topic about aspect video.\n",
    }
    for name, text in files.items():
        (docs / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(docs_pages, "pages_dir", lambda: docs)
    return docs


def test_the_listing_shows_each_topic_with_its_first_prose_line(deps, pages, capsys):
    assert run(["docs"], deps) == 0

    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines] == ["usage", "user-guide", "user-keys"]
    assert lines[0].endswith("How to run it.")
    assert lines[1].endswith("Start here.")


def test_the_listing_as_json(deps, pages, capsys):
    assert run(["docs", "--json"], deps) == 0

    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "ok"
    assert data["topics"][1] == {
        "topic": "user-guide",
        "file": "docs/USER_GUIDE.md",
        "summary": "Start here.",
    }


@pytest.mark.parametrize(
    "topic",
    ["user-guide", "USER_GUIDE.md", "docs/USER_GUIDE.md", "User_Guide", "user-g"],
)
def test_a_topic_is_found_by_slug_file_name_case_or_prefix(deps, pages, topic, capsys):
    assert run(["docs", topic], deps) == 0

    assert capsys.readouterr().out.startswith("# Guide\n")


def test_a_page_as_json(deps, pages, capsys):
    assert run(["docs", "usage", "--json"], deps) == 0

    data = json.loads(capsys.readouterr().out)
    assert (data["topic"], data["file"]) == ("usage", "docs/usage.md")
    assert data["content"].startswith("# Usage")


def test_an_exact_slug_wins_over_longer_ones(deps, pages, capsys):
    (pages / "user.md").write_text("# Just user\n", encoding="utf-8")

    assert run(["docs", "user"], deps) == 0

    assert capsys.readouterr().out.startswith("# Just user")


@pytest.mark.parametrize(
    ("topic", "words"),
    [
        ("user", ["ambiguous", "user-guide", "user-keys"]),
        ("usgae", ["unknown", "usage"]),
        ("zzzz", ["unknown"]),
        ("", ["unknown"]),
    ],
)
def test_a_wrong_topic_is_invalid_input(deps, pages, topic, words, capsys):
    assert run(["docs", topic, "--json"], deps) == 2

    error = json.loads(capsys.readouterr().out)["error"]
    assert error["type"].endswith("#invalid-input")
    assert all(word in error["detail"] for word in words)
    assert "musectl docs" in error["remediation"]


def test_search_needs_every_term_on_the_line(deps, pages, capsys):
    assert run(["docs", "--search", "VIDEO aspect"], deps) == 0

    assert capsys.readouterr().out == (
        "docs/usage.md:10: Pick an aspect ratio for video.\n"
    )


def test_search_shows_twenty_lines_and_counts_the_rest(deps, pages, capsys):
    (pages / "long.md").write_text("needle\n" * 23, encoding="utf-8")

    assert run(["docs", "--search", "needle"], deps) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == ["docs/long.md:1: needle", "docs/long.md:2: needle"]
    assert len(lines) == 21
    assert lines[-1].startswith("3 more")


def test_search_as_json(deps, pages, capsys):
    assert run(["docs", "--search", "walk", "--json"], deps) == 0

    data = json.loads(capsys.readouterr().out)
    assert data["total"] == 1
    assert data["matches"] == [
        {"file": "docs/USER_GUIDE.md", "line": 3, "text": "> A walk through."}
    ]


def test_search_without_a_match_says_so(deps, pages, capsys):
    assert run(["docs", "--search", "absent"], deps) == 0

    assert "No line" in capsys.readouterr().out


def test_an_empty_search_is_refused(deps, pages):
    assert run(["docs", "--search", "  ", "--json"], deps) == 2


def test_a_topic_and_a_search_together_are_refused(deps, pages, capsys):
    assert run(["docs", "usage", "--search", "x", "--json"], deps) == 2

    error = json.loads(capsys.readouterr().out)["error"]
    assert "not allowed with" in error["detail"]


def test_a_checkout_reads_the_repository_docs():
    assert (docs_pages.pages_dir() / "problems.md").is_file()


def test_an_installed_package_reads_its_own_pages(tmp_path, monkeypatch):
    (tmp_path / "_docs").mkdir()
    monkeypatch.setattr(docs_pages.resources, "files", lambda _: tmp_path)

    assert docs_pages.pages_dir() == tmp_path / "_docs"


def test_a_summary_is_the_whole_first_sentence_without_markdown() -> None:
    from musectl.cli.docs import _summary

    text = (
        "# Title\n\n**Date:** 2026-12-13. `mctl` makes speech from\n"
        "a [prompt](USAGE.md) of text. A second sentence.\n\nAnother paragraph.\n"
    )
    assert _summary(text) == "Date: 2026-12-13."
    assert _summary(text.replace("**Date:** 2026-12-13. ", "")) == (
        "mctl makes speech from a prompt of text."
    )
    assert _summary("# Title\n\nNo full stop\n\nNext.\n") == "No full stop"
    assert _summary("# Title only\n") == ""


def test_documentation_is_the_long_name_of_docs(capsys) -> None:
    from musectl.cli import run

    def no_deps():
        raise AssertionError("the docs command needs no gateway")

    assert run(["documentation", "usage"], no_deps) == 0
    assert capsys.readouterr().out.startswith("# Usage")


def test_a_reference_page_is_a_topic_too(deps, pages, capsys):
    (pages / "reference").mkdir()
    (pages / "reference" / "voice-list.md").write_text("# Voices\n", encoding="utf-8")

    assert run(["docs", "voice-list", "--json"], deps) == 0

    data = json.loads(capsys.readouterr().out)
    assert data["file"] == "docs/reference/voice-list.md"


def test_a_checkout_reads_the_voice_list():
    assert "reference/voice-list.md" in docs_pages.read_pages()


def test_docs_voice_list_topic_prints_offline(capsys) -> None:
    def no_deps():
        raise AssertionError("the docs command needs no gateway")

    assert run(["docs", "voice-list"], no_deps) == 0
    out = capsys.readouterr().out
    assert "Helio" in out
    assert "Measured" in out


@pytest.mark.parametrize("kind", ALL_KINDS, ids=lambda kind: kind.slug)
def test_every_problem_names_its_own_part_of_the_documentation(kind, deps, capsys):
    program, *argv = kind("x").problem.to_dict()["docs"].split()
    assert (program, argv) == ("musectl", ["docs", kind.slug])
    assert run([*argv, "--json"], deps) == 0
    shown = json.loads(capsys.readouterr().out)
    assert (shown["topic"], shown["file"]) == (kind.slug, "docs/problems.md")
    assert shown["content"].startswith(f"## {kind.slug}")
    assert f"**Exit:** {kind.exit_code}" in shown["content"]
    assert shown["content"].count("\n## ") == 0
