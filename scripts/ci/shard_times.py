"""Measured test times, and the CI slice split that uses them.

CI runs a slow shard in slices (``PYTEST_SLICE=1/2`` in ``.github/workflows/ci.yml``).
``tests/conftest.py`` hands the collected tests to ``slice_owners``, which places them
longest first, each in the slice with the least time so far. One test file can fill
several slices, so the split is by test, not by file.

``tests/test_durations.json`` maps a pytest node id to its seconds, for tests of
``LISTED_FROM_SECONDS`` or more. Any other test weighs ``DEFAULT_SECONDS``.
``tests/test_durations.meta.json`` records where the times come from. Both files are
rebuilt from a folder of JUnit reports:

    python scripts/ci/shard_times.py refresh <reports> --source ci --commit <sha>

The command prints the spread of the slices, (slowest - fastest) / mean, measured with
the new times: ``before`` for the split of the committed times, ``after`` for the
split of the new ones. A report named ``junit-<shard>-<n>.xml`` is slice ``n`` of
``<shard>``; the spreads are those of the shard that gains the most.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
DURATIONS = ROOT / "tests" / "test_durations.json"
META = ROOT / "tests" / "test_durations.meta.json"
# The mean of the tests under the listing floor, in a full local run.
DEFAULT_SECONDS = 0.05
LISTED_FROM_SECONDS = 0.5
# New times that narrow the spread by more than this open a pull request.
THRESHOLD = 0.15
SLICE_REPORT = re.compile(r"junit-(?P<shard>.+)-\d+\.xml")


def slice_owners(
    tests: Sequence[str], parts: int, durations: Mapping[str, float]
) -> list[int]:
    """The slice (0-based) of each test: longest first, to the slice with the least time.

    Ties go by test id, then to the lowest slice, so that the split depends only on the
    tests and the times: every xdist worker of a shard computes the same one.
    """
    weights = [durations.get(test, DEFAULT_SECONDS) for test in tests]
    loads = [0.0] * parts
    owners = [0] * len(tests)
    for index in sorted(range(len(tests)), key=lambda i: (-weights[i], tests[i])):
        lightest = loads.index(min(loads))
        owners[index] = lightest
        loads[lightest] += weights[index]
    return owners


def spread(owners: Sequence[int], seconds: Sequence[float], parts: int) -> float:
    """(slowest - fastest) / mean of the slices' total seconds."""
    loads = [0.0] * parts
    for owner, time in zip(owners, seconds, strict=True):
        loads[owner] += time
    mean = sum(loads) / parts
    return (max(loads) - min(loads)) / mean if mean else 0.0


def node_id(classname: str, name: str) -> str:
    """The pytest node id of a JUnit test case.

    pytest writes the node id's path with dots and without ``.py``; a test class
    starts with ``Test``, as pytest collects it.
    """
    parts = classname.split(".")
    module = next(
        (i for i, part in enumerate(parts) if part.startswith("Test")), len(parts)
    )
    return "::".join(["/".join(parts[:module]) + ".py", *parts[module:], name])


def read_report(path: Path) -> dict[str, float]:
    """Seconds per node id in one JUnit report."""
    # The reports come from this repository's own CI runs.
    cases = ElementTree.parse(path).getroot().iter("testcase")  # noqa: S314
    return {
        node_id(case.get("classname", ""), case.get("name", "")): float(
            case.get("time", 0)
        )
        for case in cases
    }


def load_durations(path: Path = DURATIONS) -> dict[str, float]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _spread_with(
    reports: Sequence[Mapping[str, float]], durations: Mapping[str, float]
) -> float:
    """The spread of one shard's measured times when ``durations`` splits it."""
    measured = {test: time for report in reports for test, time in report.items()}
    tests = sorted(measured)
    owners = slice_owners(tests, len(reports), durations)
    return spread(owners, [measured[t] for t in tests], len(reports))


def _write_json(path: Path, data: Mapping[str, object]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


def refresh(
    reports: Path,
    *,
    source: str,
    commit: str,
    date: str,
    durations: Path = DURATIONS,
    meta: Path = META,
) -> dict[str, str]:
    """Rebuild both files from the reports under a folder and measure the spread."""
    measured: dict[str, float] = {}
    sliced: dict[str, list[dict[str, float]]] = {}
    for path in sorted(reports.rglob("*.xml")):
        report = read_report(path)
        for test, time in report.items():
            measured[test] = max(time, measured.get(test, 0.0))
        if found := SLICE_REPORT.fullmatch(path.name):
            sliced.setdefault(found["shard"], []).append(report)
    times = {
        test: round(measured[test], 2)
        for test in sorted(measured)
        if measured[test] >= LISTED_FROM_SECONDS
    }
    committed = load_durations(durations)
    spreads = [
        (_spread_with(shard, committed), _spread_with(shard, times))
        for shard in sliced.values()
    ]
    before, after = max(spreads, key=lambda pair: pair[0] - pair[1], default=(0.0, 0.0))
    _write_json(durations, times)
    _write_json(meta, {"source": source, "commit": commit, "date": date})
    return {
        "before": f"{before:.2f}",
        "after": f"{after:.2f}",
        "refresh": "true" if before - after > THRESHOLD else "false",
    }


def commit_request(repository: str, branch: str, head: str) -> dict[str, object]:
    """The GraphQL request that commits both files to an existing ``branch`` at ``head``."""
    additions = [
        {
            "path": path.relative_to(ROOT).as_posix(),
            "contents": base64.b64encode(path.read_bytes()).decode("ascii"),
        }
        for path in (DURATIONS, META)
    ]
    return {
        "query": "mutation($input: CreateCommitOnBranchInput!) "
        "{ createCommitOnBranch(input: $input) { commit { oid } } }",
        "variables": {
            "input": {
                "branch": {"repositoryNameWithOwner": repository, "branchName": branch},
                "expectedHeadOid": head,
                "message": {"headline": "ci: refresh the measured test times"},
                "fileChanges": {"additions": additions},
            }
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    rebuild = commands.add_parser(
        "refresh", help="rebuild the times from JUnit reports"
    )
    rebuild.add_argument("reports", type=Path, help="folder searched for *.xml reports")
    rebuild.add_argument("--source", required=True, help="where the reports come from")
    rebuild.add_argument("--commit", required=True, help="the commit that was measured")
    rebuild.add_argument("--date", default=datetime.now(UTC).date().isoformat())
    request = commands.add_parser(
        "commit-request", help="print the request that commits both files"
    )
    for name in ("repository", "branch", "head"):
        request.add_argument(name)
    args = parser.parse_args(argv)
    if args.command == "commit-request":
        print(json.dumps(commit_request(args.repository, args.branch, args.head)))
        return 0
    result = refresh(
        args.reports, source=args.source, commit=args.commit, date=args.date
    )
    for key, value in result.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
