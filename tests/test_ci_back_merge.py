"""The gate that keeps every release inside ``develop``."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts.ci.check_back_merge import missing_releases

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def run(*args: str) -> None:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        plain = ("-c", "core.hooksPath=", "-c", "commit.gpgsign=false")
        subprocess.run(
            ["git", *identity, *plain, "-C", str(tmp_path), *args],
            check=True,
            capture_output=True,
        )

    monkeypatch.chdir(tmp_path)
    run("init", "-b", "develop")
    run("commit", "--allow-empty", "-m", "start")
    return run


def test_a_release_outside_develop_is_named_until_it_is_merged_back(git) -> None:
    assert missing_releases() == []  # nothing is released

    git("tag", "--no-sign", "v0.9.0")
    git("switch", "-c", "release")
    git("commit", "--allow-empty", "-m", "release")
    git("tag", "--no-sign", "v0.10.0")
    assert missing_releases() == []  # the merge-back pull request itself

    git("switch", "develop")
    git("commit", "--allow-empty", "-m", "feature")
    assert missing_releases() == ["v0.10.0"]

    git("merge", "--no-ff", "release", "-m", "merge back")
    assert missing_releases() == []


def test_an_older_release_is_still_named_after_a_newer_one_is_merged_back(git) -> None:
    git("switch", "-c", "release")
    git("commit", "--allow-empty", "-m", "never merged back")
    git("tag", "--no-sign", "v0.5.0")
    git("switch", "develop")
    git("commit", "--allow-empty", "-m", "the next release")
    git("tag", "--no-sign", "v0.6.0")

    assert missing_releases() == ["v0.5.0"]


def test_a_release_candidate_is_not_waited_for(git) -> None:
    git("switch", "-c", "release")
    git("commit", "--allow-empty", "-m", "candidate")
    git("tag", "--no-sign", "v1.0.0rc1")
    git("switch", "develop")

    assert missing_releases() == []


def test_the_required_check_runs_the_gate_for_develop_only() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    static = workflow.split("\n  static:\n", 1)[1].split("\n  tests:\n", 1)[0]
    step = static.split("- name: Every release is merged back\n", 1)[1]
    condition, command = step.splitlines()[:2]

    assert "fetch-depth: 0" in static  # the tags and the history
    assert condition.strip() == (
        "if: github.base_ref == 'develop' || github.ref == 'refs/heads/develop'"
    )
    assert command.strip() == "run: python3 scripts/ci/check_back_merge.py"
