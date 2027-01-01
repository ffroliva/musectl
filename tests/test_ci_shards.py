"""The pull-request pipeline runs every test once and ends within its time budget.

The workflow is read as text, so it keeps one shape: jobs indented by two spaces,
job keys by four, inline ``needs`` lists and one ``include`` entry per shard.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path, PurePosixPath

import pytest

from scripts.ci.shard_times import SLICE_REPORT, load_durations, slice_owners

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
WORKFLOW = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
SHARD_TIMES = ROOT / ".github" / "workflows" / "shard-times.yml"

AGGREGATE = "Lint, types and tests"
BUDGET_MINUTES = 5
# Checks that are not part of the aggregate: SonarQube Cloud is a required check of its own,
# and a pull request skips the documentation tests on the other systems.
NOT_TESTS = {"sonar", "tests-os-docs"}
# The jobs that together run the whole suite, on Ubuntu and on the other systems.
LINUX = ("tests",)
OTHER_SYSTEMS = ("tests-os", "tests-os-docs")
# Excluded from the default run by pyproject.toml.
NEVER_IN_CI = ("tools/inspect/", "tests/e2e/test_live_commands.py")
# An import that drives a browser, so its test file needs a shard that installs one.
BROWSER_DRIVERS = re.compile(
    r"^\s*from (playwright\.\w+_api|musectl\.adapters\.browser(\.\w+)*) import",
    flags=re.MULTILINE,
)


def _jobs() -> dict[str, str]:
    body = WORKFLOW.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):\n", body, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _key(job: str, key: str) -> str | None:
    found = re.search(rf"^    {key}: (.+)$", job, flags=re.MULTILINE)
    return found.group(1).strip() if found else None


def _needs(job: str) -> list[str]:
    value = _key(job, "needs")
    return [name.strip() for name in value.strip("[]").split(",")] if value else []


def _shards(jobs: tuple[str, ...] = LINUX) -> list[tuple[str, list[str], bool]]:
    entries = re.findall(
        r"- shard: (\S+)\n\s+paths: (.+)\n\s+browser: (true|false)\n",
        "".join(_jobs()[job] for job in jobs),
    )
    return [
        (name, paths.split(), browser == "true") for name, paths, browser in entries
    ]


def _runs(paths: list[str], test_file: str) -> bool:
    ignored = [p.removeprefix("--ignore=") for p in paths if p.startswith("--ignore=")]
    wanted = [p for p in paths if not p.startswith("-")]

    def under(roots: list[str]) -> bool:
        return any(PurePosixPath(test_file).is_relative_to(root) for root in roots)

    return under(wanted) and not under(ignored)


def _shards_running(test_file: str, jobs: tuple[str, ...] = LINUX) -> list[str]:
    return [name for name, paths, _ in _shards(jobs) if _runs(paths, test_file)]


def _test_files() -> list[str]:
    files = (p.relative_to(ROOT).as_posix() for p in TESTS.rglob("test_*.py"))
    return sorted(f for f in files if not f.startswith(NEVER_IN_CI))


def _slices(jobs: tuple[str, ...] = LINUX) -> dict[str, str]:
    return dict(
        re.findall(
            r"- shard: (\S+)\n\s+paths: .+\n\s+browser: \w+\n\s+slice: (\d+/\d+)\n",
            "".join(_jobs()[job] for job in jobs),
        )
    )


def _run_blocks(text: str) -> list[str]:
    """Every ``run:`` value of a workflow, with the lines of a block."""
    blocks = []
    lines = text.splitlines()
    for number, line in enumerate(lines):
        found = re.match(r"^( *)(?:- )?run: (.*)$", line)
        if not found:
            continue
        depth, block = len(found.group(1)), [found.group(2)]
        for rest in lines[number + 1 :]:
            if rest.strip() and len(rest) - len(rest.lstrip()) <= depth:
                break
            block.append(rest)
        blocks.append("\n".join(block))
    return blocks


def test_a_push_does_not_cancel_the_scheduled_run() -> None:
    # The scheduled run is the only automatic macOS check of develop.
    assert "\n  group: ci-${{ github.event_name }}-${{ github.ref }}\n" in WORKFLOW


def test_the_windows_shards_report_the_time_of_each_test() -> None:
    # Only the develop push feeds the weekly refresh; Windows is slower.
    assert "junit" not in _jobs()["tests"]
    job = _jobs()["tests-os"]
    assert (
        "- if: matrix.os == 'windows-latest' && github.event_name == 'push' && "
        "github.ref == 'refs/heads/develop'\n        uses: actions/upload-artifact@"
        in job
    )
    assert "JUNIT_XML: junit-${{ matrix.shard }}.xml\n" in job
    # The call only: the site build is a shared fixture that lands on any one test.
    assert '--junitxml="$JUNIT_XML" -o junit_duration_report=call\n' in job
    upload = job.split("name: junit-${{ matrix.shard }}\n", 1)[1].split("\n      - ")[0]
    assert "path: junit-${{ matrix.shard }}.xml\n" in upload
    assert "if-no-files-found: error" in upload
    days = re.search(r"retention-days: (\d+)\n", upload)
    assert days
    assert int(days.group(1)) <= 7
    # The refresh reads a sliced shard's reports by their names.
    sliced = _slices(OTHER_SYSTEMS)
    for name, _, _ in _shards(OTHER_SYSTEMS):
        assert bool(SLICE_REPORT.fullmatch(f"junit-{name}.xml")) is (name in sliced)


def test_uv_keeps_its_files_on_the_drive_of_the_project() -> None:
    # On Windows the default is another drive: uv then copies every file instead of
    # linking it, and the packages take 18 to 28 s of a two-minute job instead of 4 s.
    job = _jobs()["tests-os"]
    assert "\n          cache-local-path: ${{ runner.temp }}/uv-cache\n" in job


def test_no_workflow_expression_reaches_a_shell_script() -> None:
    for text in (WORKFLOW, SHARD_TIMES.read_text(encoding="utf-8")):
        blocks = _run_blocks(text)
        assert blocks
        assert [block for block in blocks if "${{" in block] == []
    assert _run_blocks("      - run: |\n          a ${{ x }}\n      - b\n") == [
        "|\n          a ${{ x }}"
    ]


def test_the_shard_times_refresh_weekly_with_the_least_rights() -> None:
    text = SHARD_TIMES.read_text(encoding="utf-8")
    assert re.search(r"^  schedule:\n    - cron: ", text, flags=re.MULTILINE)
    assert "\n  workflow_dispatch:\n" in text
    assert "\npermissions: {}\n" in text
    rights = re.findall(r"^      ([\w-]+): (read|write)\b", text, flags=re.MULTILINE)
    assert sorted(rights) == [
        ("actions", "read"),
        ("contents", "write"),
        ("pull-requests", "write"),
    ]
    assert "secrets." not in text
    assert "GH_TOKEN: ${{ github.token }}" in text
    # The newest successful push to develop with a report for every shard. A pull request
    # from a fork's own "develop" branch is not one.
    assert "--branch develop --event push --status success" in text
    # A failed listing stops the job; "for run in $(gh ...)" would hide it.
    assert "runs=$(gh run list " in text
    assert "in $(" not in text
    # The Ubuntu shards write no report, so only the entries from tests-os on count.
    count = "expected=$(sed -n '/^  tests-os:/,$p' .github/workflows/ci.yml | grep -c -- '- shard: ')"
    assert count in text
    counted = WORKFLOW[WORKFLOW.index("\n  tests-os:\n") :].count("- shard: ")
    assert counted == len(_shards(OTHER_SYSTEMS))
    assert "scripts/ci/shard_times.py refresh .junit --source ci" in text
    assert "if: steps.drift.outputs.refresh == 'true'" in text
    # GitHub signs a commit made through the API.
    assert "shard_times.py commit-request" in text
    assert "git push" not in text
    assert "--base develop" in text
    # The actions ci.yml already pins.
    uses = re.findall(r"uses: (\S+@[0-9a-f]{40}) #", text)
    assert uses
    assert all(pin in WORKFLOW for pin in uses)
    assert "persist-credentials: false" in text


def test_failed_shard_times_refresh_removes_its_branch() -> None:
    text = SHARD_TIMES.read_text(encoding="utf-8")
    create = 'gh api "repos/$GITHUB_REPOSITORY/git/refs" -f ref="refs/heads/$branch"'
    assert create in text
    assert "trap 'status=$?; gh api --method DELETE" in text
    assert text.index("trap 'status=$?; gh api --method DELETE") > text.index(create)
    assert "trap - EXIT\n" in text
    assert text.index("trap - EXIT") > text.index("gh pr create")
    assert "The commit is on $branch" not in text


@pytest.mark.parametrize("jobs", [LINUX, OTHER_SYSTEMS])
def test_every_test_file_runs_once_in_one_shard_or_across_all_its_slices(
    jobs: tuple[str, ...],
) -> None:
    assert len(_shards(jobs)) >= 2
    sliced = _slices(jobs)
    for test_file in _test_files():
        running = _shards_running(test_file, jobs)
        parts = sorted(sliced.get(name, "1/1") for name in running)
        count = len(running)
        assert count, test_file
        assert parts == [f"{i}/{count}" for i in range(1, count + 1)], test_file
        assert len({tuple(p) for name, p, _ in _shards(jobs) if name in running}) == 1


def _collected(slice_of: str, ci: str = "true") -> list[str]:
    command = [sys.executable, "-m", "pytest", "tests/test_ci_shards.py"]
    done = subprocess.run(
        [*command, "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT,
        env=os.environ | {"PYTEST_SLICE": slice_of, "CI": ci},
        check=True,
        capture_output=True,
        text=True,
    )
    return [line for line in done.stdout.splitlines() if "::" in line]


def test_the_slices_of_a_shard_split_its_tests_between_them() -> None:
    everything, first, second = (_collected(part) for part in ("", "1/2", "2/2"))
    assert first
    assert second
    assert not set(first) & set(second)
    assert sorted(first + second) == sorted(everything)
    # By measured time, each slice in collection order.
    owners = slice_owners(everything, 2, load_durations())
    actual = [first, second]
    expected = [
        [test for test, owner in zip(everything, owners, strict=True) if owner == part]
        for part in (0, 1)
    ]
    assert actual == expected


def test_a_slice_left_in_a_local_shell_skips_nothing() -> None:
    assert _collected("1/2", ci="") == _collected("", ci="")


@pytest.mark.parametrize("jobs", [LINUX, OTHER_SYSTEMS])
def test_a_new_test_directory_lands_in_the_core_shards_without_an_edit(
    jobs: tuple[str, ...],
) -> None:
    core = [name for name, _, _ in _shards(jobs) if name.startswith("core")]
    assert core
    assert _shards_running("tests/new_area/test_new.py", jobs) == core
    assert _shards_running("tests/test_new.py", jobs) == core


def test_a_shard_without_a_browser_runs_no_browser_test() -> None:
    job = _jobs()["tests"]
    install = job.split("playwright install")[0].rsplit("- ", 1)[1]
    assert "if: matrix.browser" in install
    every = _shards(LINUX) + _shards(OTHER_SYSTEMS)
    without = [paths for _, paths, browser in every if not browser]
    assert without
    for test_file in _test_files():
        if BROWSER_DRIVERS.search((ROOT / test_file).read_text(encoding="utf-8")):
            assert not any(_runs(paths, test_file) for paths in without), test_file


@pytest.mark.parametrize(
    ("line", "drives"),
    [
        ("from playwright.async_api import Page", True),
        ("from musectl.adapters.browser import launch", True),
        ("    from musectl.adapters.browser.navigation import open_page", True),
        ("from musectl.adapters.browserless import x", False),
        ("from musectl.adapters.session_store import SessionStore", False),
        ("import playwright", False),
    ],
)
def test_the_browser_driver_pattern_matches_every_driver_import(
    line: str, drives: bool
) -> None:
    assert bool(BROWSER_DRIVERS.search(f"x = 1\n{line}\n")) is drives


def test_shards_leave_the_coverage_floor_to_the_combined_report() -> None:
    jobs = _jobs()
    shard = jobs["tests"]
    coverage = next(j for j in jobs.values() if _key(j, "name") == AGGREGATE)
    assert "COVERAGE_FILE: .coverage.${{ matrix.shard }}" in shard
    assert "--cov-fail-under=0" in shard
    assert "include-hidden-files: true" in shard
    assert "if-no-files-found: error" in shard
    assert "coverage" not in jobs
    assert "tests" in _needs(coverage)
    # The results are checked before any coverage work, and no step outlives that check.
    assert coverage.index("RESULTS:") < coverage.index("coverage combine")
    steps = coverage.split("\n    steps:\n", 1)[1]
    assert "always()" not in steps
    assert "continue-on-error" not in steps
    assert re.search(r"run: uv run --frozen coverage report\n", coverage)
    assert "--fail-under=95" in coverage
    scan = jobs["sonar"]
    assert "sonarqube-scan-action@" in scan
    assert "tests" in _needs(scan)
    assert "coverage xml" in scan
    assert (
        "-Dsonar.qualitygate.wait=true" in scan
    )  # the job fails with the quality gate
    assert "sonarqube-scan-action@" not in coverage
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "fail_under = 90\n" in pyproject
    assert "relative_files = true" in pyproject


def test_a_failed_security_scan_blocks_a_merge() -> None:
    jobs = _jobs()
    aggregate = next(job for job in jobs.values() if _key(job, "name") == AGGREGATE)
    assert {"security", "sharpit"} <= set(_needs(aggregate))
    security = jobs["security"]
    for tool in (
        '/gitleaks" git ',
        "--remerge-diff",  # the resolution of a merge can hold a secret too
        "pip-audit",
        "zizmor",
        "dependency-review-action@",
    ):
        assert tool in security
    # A step that may fail in silence is no gate.
    assert "continue-on-error" not in security + jobs["sharpit"]
    assert 'report-only: "false"' in jobs["sharpit"]


def test_the_required_check_needs_every_other_test_job() -> None:
    jobs = _jobs()
    named = [key for key, job in jobs.items() if _key(job, "name") == AGGREGATE]
    assert len(named) == 1
    aggregate = jobs[named[0]]
    assert set(_needs(aggregate)) == set(jobs) - NOT_TESTS - {named[0]}
    # Without always() a failed dependency skips the job, and a skip passes.
    assert _key(aggregate, "if") == "${{ always() }}"
    assert "RESULTS: ${{ join(needs.*.result, ' ') }}" in aggregate


@pytest.mark.parametrize(
    ("results", "passes"),
    [
        ("success success", True),
        ("success failure", False),
        ("success skipped", False),
        ("cancelled success", False),
        ("", False),
    ],
)
def test_the_verdict_passes_only_when_every_result_is_success(
    results: str, passes: bool
) -> None:
    aggregate = next(j for j in _jobs().values() if _key(j, "name") == AGGREGATE)
    assert "shell: python" in aggregate
    block = aggregate.split("run: |\n", 1)[1].split("\n      - ", 1)[0]
    script = textwrap.dedent(block)
    done = subprocess.run(
        [sys.executable, "-c", script],
        env=os.environ | {"RESULTS": results},
        check=False,
        capture_output=True,
    )
    assert (done.returncode == 0) is passes


def _runners(job: str) -> tuple[set[str], set[str]]:
    """The runners of a pull request or a push to develop, and of every other event."""
    found = re.search(
        r"os: \$\{\{ \(github\.event_name == 'pull_request' \|\| "
        r"github\.event_name == 'push' && github\.ref != 'refs/heads/main'\) && "
        r"fromJSON\('(.+?)'\) \|\| fromJSON\('(.+?)'\) \}\}\n",
        _jobs().get(job, ""),
    )
    assert found, f"{job} has no per-event runner matrix"
    fast, full = (set(json.loads(group)) for group in found.groups())
    return fast, full


def test_macos_joins_only_on_main_the_schedule_and_manual_runs() -> None:
    assert "    branches: [develop, main]\n" in WORKFLOW
    windows = {"windows-latest"}
    assert _runners("tests-os") == (windows, windows | {"macos-latest"})
    assert _runners("tests-os-docs") == (windows, windows | {"macos-latest"})
    linux = windows | {"ubuntu-latest"}
    assert _runners("first-run") == (linux, linux | {"macos-latest"})
    for job in (*OTHER_SYSTEMS, "first-run"):
        assert "runs-on: ${{ matrix.os }}" in _jobs()[job]


def test_a_pull_request_runs_few_enough_jobs_to_start_them_all_at_once() -> None:
    # The account runs 20 jobs at a time, and three other workflows start jobs as well.
    waiting = {"verdict", "sonar", "tests-os-docs"}
    matrix = {"tests": len(_shards()), "tests-os": len(_shards(("tests-os",)))}
    matrix["first-run"] = len(_runners("first-run")[0])
    assert sum(matrix.get(key, 1) for key in _jobs() if key not in waiting) <= 20


def test_only_the_documentation_tests_wait_for_the_push_on_the_other_systems() -> None:
    late = _jobs()["tests-os-docs"]
    assert _key(late, "if") == "github.event_name != 'pull_request'"
    assert _key(_jobs()["tests-os"], "if") is None
    for test_file in _test_files():
        in_docs = test_file.startswith("tests/docs/")
        assert bool(_shards_running(test_file, ("tests-os-docs",))) is in_docs, (
            test_file
        )


def test_the_other_systems_run_their_shards_without_coverage() -> None:
    jobs = _jobs()
    job = jobs.get("tests-os", "")
    assert "steps: &os-steps\n" in job
    assert "steps: *os-steps\n" in jobs["tests-os-docs"]
    # An axis: without it each include entry overwrites the one before it.
    for key in OTHER_SYSTEMS:
        names = ", ".join(name for name, _, _ in _shards((key,)))
        assert f"shard: [{names}]\n" in jobs[key]
    install = job.split("playwright install")[0].rsplit("- ", 1)[1]
    assert "if: matrix.browser" in install
    for shards_job in (jobs["tests"], job):
        assert "PYTEST_SLICE: ${{ matrix.slice }}\n" in shards_job
    # pwsh, the Windows default, neither expands nor splits $PATHS.
    assert "shell: bash" in job
    assert "run: uv run --frozen pytest $PATHS -q -n auto --no-cov -rs " in job
    assert "coverage" not in job.lower()
    # The oldest supported Python, not whatever the runner image ships.
    assert 'python-version: "3.12"\n' in job


def test_the_first_run_follows_the_readme_with_the_built_wheel() -> None:
    job = _jobs().get("first-run", "")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    scripts = re.findall(r"^(?:curl|irm) \S*.*/(install\.\w+) \|", readme, re.MULTILINE)
    assert scripts == ["install.sh", "install.ps1"]
    for script in scripts:
        assert job.count(f"docs/{script}") == 2, "install, then repair"
    assert "uv build --wheel" in job
    assert "chromium.launch(headless=True)" in job
    # The scripts install the wheel of this commit, not the release on PyPI.
    assert job.count("MUSECTL_INSTALL_SPEC") == 2
    assert "enable-cache: false" in job
    assert "musectl --version" in job
    assert "mctl --version" in job
    assert "musectl docs" in job
    assert "shell: bash" in job
    assert "uv sync" not in job


def test_every_job_has_a_timeout_and_the_critical_path_fits_the_budget() -> None:
    jobs = _jobs()
    missing = [key for key, job in jobs.items() if not _key(job, "timeout-minutes")]
    assert not missing
    # One minute leaves no margin for setup on a slow runner.
    limits = {key: _key(job, "timeout-minutes") for key, job in jobs.items()}
    assert (limits["static"], limits["tests"], limits["verdict"]) == ("2", "2", "3")
    assert (limits["tests-os"], limits["first-run"]) == ("2", "2")
    assert limits["tests-os-docs"] == "2"

    def longest(key: str) -> int:
        before = max((longest(n) for n in _needs(jobs[key])), default=0)
        return before + int(_key(jobs[key], "timeout-minutes") or 0)

    assert max(longest(key) for key in jobs) <= BUDGET_MINUTES


def test_the_documentation_site_is_built_in_one_place() -> None:
    builders = [
        path.name
        for path in sorted((TESTS / "docs").glob("*.py"))
        if re.search(r'"mkdocs",\s*"build"', path.read_text(encoding="utf-8"))
    ]
    assert builders == ["conftest.py"]
