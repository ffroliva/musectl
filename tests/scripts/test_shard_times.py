"""The CI slices split their tests by measured time, and the times rebuild from JUnit reports."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from scripts.ci import shard_times
from scripts.ci.shard_times import DEFAULT_SECONDS, node_id, slice_owners, spread

ROOT = Path(__file__).resolve().parents[2]


def test_the_longest_test_goes_first_to_the_slice_with_the_least_time() -> None:
    tests = ["t1", "t2", "t3", "t4"]
    durations = {"t1": 1.0, "t2": 5.0, "t3": 3.0, "t4": 2.0}
    assert slice_owners(tests, 2, durations) == [0, 0, 1, 1]


def test_a_test_without_a_measured_time_weighs_the_default() -> None:
    assert DEFAULT_SECONDS < shard_times.LISTED_FROM_SECONDS
    assert slice_owners(["slow", "a", "b", "c"], 2, {"slow": 1.0}) == [0, 1, 1, 1]


def test_the_split_depends_on_the_tests_and_not_on_their_order() -> None:
    tests = [f"t{i}" for i in range(9)]
    durations = {"t2": 2.0, "t5": 0.7, "t7": 0.7}
    forward = dict(zip(tests, slice_owners(tests, 3, durations), strict=True))
    backward = tests[::-1]
    reverse = dict(zip(backward, slice_owners(backward, 3, durations), strict=True))
    assert forward == reverse
    assert set(forward.values()) == {0, 1, 2}


def test_every_process_computes_the_same_split() -> None:
    # Each xdist worker collects and slices on its own; they must agree.
    script = textwrap.dedent(
        """
        from scripts.ci.shard_times import slice_owners
        tests = [f"tests/t.py::test_{i}[{i % 7}]" for i in range(300)]
        durations = {t: (i % 11) / 4 for i, t in enumerate(tests) if i % 3 == 0}
        print(slice_owners(tests, 4, durations))
        """
    )
    outputs = {
        subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env=os.environ | {"PYTHONHASHSEED": seed},
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        for seed in ("0", "1")
    }
    assert len(outputs) == 1


def test_the_spread_is_the_gap_between_slices_over_their_mean() -> None:
    assert spread([0, 0, 1, 1], [1.0, 5.0, 3.0, 2.0], 2) == pytest.approx(1 / 5.5)
    assert spread([], [], 2) == 0.0


@pytest.mark.parametrize(
    ("classname", "name", "expected"),
    [
        ("tests.test_cli", "test_help", "tests/test_cli.py::test_help"),
        (
            "tests.docs.test_site_builder",
            "test_width[usage/-1.5]",
            "tests/docs/test_site_builder.py::test_width[usage/-1.5]",
        ),
        (
            "tests.cli.test_x.TestGroup",
            "test_y[a.b]",
            "tests/cli/test_x.py::TestGroup::test_y[a.b]",
        ),
        (
            "tests.cli.test_x.TestGroup.TestInner",
            "test_z",
            "tests/cli/test_x.py::TestGroup::TestInner::test_z",
        ),
    ],
)
def test_a_junit_case_maps_back_to_its_node_id(
    classname: str, name: str, expected: str
) -> None:
    assert node_id(classname, name) == expected


SAMPLE = """
import pytest

@pytest.mark.parametrize("value", ["a.b/c", "1.5", "x-y"])
def test_function(value):
    pass

class TestGroup:
    @pytest.mark.parametrize("value", [1, 2])
    def test_method(self, value):
        pass

    class TestInner:
        def test_nested(self):
            pass
"""


def test_every_case_of_a_real_junit_report_maps_to_a_collected_node_id(
    tmp_path: Path,
) -> None:
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "tests" / "area").mkdir(parents=True)
    (tmp_path / "tests" / "area" / "test_sample.py").write_text(SAMPLE, "utf-8")
    report = tmp_path / "report.xml"
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "-v", "-p", "no:cacheprovider"]
        + ["-p", "no:xdist", f"--junitxml={report}"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    collected = re.findall(r"^(\S+::\S+) PASSED", done.stdout, flags=re.MULTILINE)
    assert len(collected) == 6
    assert sorted(shard_times.read_report(report)) == sorted(collected)


def _report(path: Path, cases: dict[str, float]) -> None:
    rows = "".join(
        f'<testcase classname="{test.rsplit("::", 1)[0][:-3].replace("/", ".")}" '
        f'name="{test.rsplit("::", 1)[1]}" time="{seconds}" />'
        for test, seconds in cases.items()
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'<?xml version="1.0"?><testsuites><testsuite name="pytest">{rows}'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )


SITE = "tests/docs/test_site.py::test_"


def test_the_refresh_rebuilds_both_files_and_measures_the_current_split(
    tmp_path: Path,
) -> None:
    reports = tmp_path / "reports"
    _report(reports / "junit-site-1" / "junit-site-1.xml", {f"{SITE}a": 4.0})
    _report(
        reports / "junit-site-2" / "junit-site-2.xml",
        {f"{SITE}b": 0.1, f"{SITE}c": 4.0, f"{SITE}d": 0.1},
    )
    _report(
        reports / "junit-cli" / "junit-cli.xml", {"tests/cli/test_x.py::test_s": 0.7}
    )
    durations, meta = tmp_path / "durations.json", tmp_path / "meta.json"
    durations.write_text("{}\n", encoding="utf-8")

    def run() -> dict[str, str]:
        return shard_times.refresh(
            reports,
            source="ci",
            commit="abc123",
            date="2026-12-27",
            durations=durations,
            meta=meta,
        )

    # With no times, a and c share a slice: 8 s against 0.2 s.
    assert run() == {"before": "1.90", "after": "0.00", "refresh": "true"}
    text = durations.read_text(encoding="utf-8")
    assert text.endswith("}\n")
    assert json.loads(text) == {
        "tests/cli/test_x.py::test_s": 0.7,
        f"{SITE}a": 4.0,
        f"{SITE}c": 4.0,
    }
    assert list(json.loads(text)) == sorted(json.loads(text))
    assert json.loads(meta.read_text(encoding="utf-8")) == {
        "source": "ci",
        "commit": "abc123",
        "date": "2026-12-27",
    }
    assert run()["refresh"] == "false"


def test_a_shard_that_new_times_cannot_balance_asks_for_no_refresh(
    tmp_path: Path,
) -> None:
    # One test is longer than all the others together: every split is uneven.
    reports = tmp_path / "reports"
    _report(reports / "junit-site-1.xml", {f"{SITE}long": 9.0})
    _report(reports / "junit-site-2.xml", {f"{SITE}a": 1.0, f"{SITE}b": 1.0})

    def run() -> dict[str, str]:
        return shard_times.refresh(
            reports,
            source="ci",
            commit="abc",
            date="2026-01-01",
            durations=tmp_path / "times.json",
            meta=tmp_path / "meta.json",
        )

    run()
    result = run()  # The best times are already committed.
    assert float(result["after"]) > shard_times.THRESHOLD
    assert result["refresh"] == "false"


def test_a_shard_that_stays_uneven_does_not_hide_the_drift_of_another(
    tmp_path: Path,
) -> None:
    reports = tmp_path / "reports"
    _report(reports / "junit-site-1.xml", {f"{SITE}long": 9.0})
    _report(reports / "junit-site-2.xml", {f"{SITE}a": 1.0, f"{SITE}b": 1.0})
    _report(reports / "junit-docs-1.xml", {f"{SITE}c": 2.0, f"{SITE}d": 4.0})
    _report(reports / "junit-docs-2.xml", {f"{SITE}e": 2.0})
    times = tmp_path / "times.json"
    old = {"long": 9.0, "a": 1.0, "b": 1.0, "c": 4.0, "d": 2.0, "e": 2.0}
    times.write_text(json.dumps({f"{SITE}{name}": t for name, t in old.items()}))
    assert shard_times.refresh(
        reports,
        source="ci",
        commit="abc",
        date="2026-01-01",
        durations=times,
        meta=tmp_path / "meta.json",
    ) == {"before": "1.00", "after": "0.00", "refresh": "true"}


def test_the_committed_times_list_only_slow_tests_in_order() -> None:
    assert shard_times.DURATIONS.is_file()
    times = json.loads(shard_times.DURATIONS.read_text("utf-8"))
    assert times
    assert list(times) == sorted(times)
    assert min(times.values()) >= shard_times.LISTED_FROM_SECONDS
    assert shard_times.load_durations() == times
    meta = json.loads((ROOT / "tests" / "test_durations.meta.json").read_text("utf-8"))
    assert set(meta) == {"source", "commit", "date"}


def test_the_commit_request_has_the_shape_github_accepts(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # CreateCommitOnBranchInput: a message object, and base64 contents.
    assert shard_times.main(["commit-request", "o/r", "b", "abc"]) == 0
    sent = json.loads(capsys.readouterr().out)
    assert "createCommitOnBranch(input: $input)" in sent["query"]
    sent = sent["variables"]["input"]
    assert sent["branch"] == {"repositoryNameWithOwner": "o/r", "branchName": "b"}
    assert sent["expectedHeadOid"] == "abc"
    assert sent["message"]["headline"].startswith("ci: ")
    files = {a["path"]: a["contents"] for a in sent["fileChanges"]["additions"]}
    assert set(files) == {"tests/test_durations.json", "tests/test_durations.meta.json"}
    for path, contents in files.items():
        assert base64.b64decode(contents) == (ROOT / path).read_bytes()
