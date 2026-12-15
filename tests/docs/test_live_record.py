"""Gate: final releases must ship a complete live verification results table."""

from __future__ import annotations

import argparse
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from musectl.cli import build_parser

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
_PRERELEASE = re.compile(r"(?:a|b|rc|dev)", re.IGNORECASE)


def is_final_version(version: str) -> bool:
    """True when ``version`` has no pre-release or dev marker (a, b, rc, dev)."""
    return _PRERELEASE.search(version) is None


def leaf_commands(parser: argparse.ArgumentParser, prefix: str = "") -> Iterator[str]:
    """Yield every leaf command path registered on ``parser``."""
    groups = [
        action
        for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    ]
    if not groups:
        if prefix:
            yield prefix
        return
    for group in groups:
        for name, child in group.choices.items():
            yield from leaf_commands(child, f"{prefix} {name}".strip())


def _results_section(markdown: str) -> str:
    match = re.search(
        r"^##[ \t]+Results[ \t]*$(.*?)(?:^##[ \t]+|\Z)",
        markdown,
        re.MULTILINE | re.DOTALL,
    )
    return match.group(1) if match else ""


def _command_cells(markdown: str) -> list[str]:
    """Return the first-column text of each data row in the ``## Results`` table."""
    section = _results_section(markdown)
    rows: list[str] = []
    in_table = False
    header_seen = False
    for raw in section.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            if in_table:
                break
            continue
        in_table = True
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not cells:
            continue
        if not header_seen:
            header_seen = True
            continue
        if all(set(cell) <= {"-", ":"} and cell for cell in cells):
            continue
        if "pending" not in (cell.lower() for cell in cells):
            rows.append(cells[0])
    return rows


def commands_in_results_table(markdown: str, leaves: set[str]) -> set[str]:
    """Return the subset of ``leaves`` that have their own row in ``## Results``."""
    found: set[str] = set()
    for cell in _command_cells(markdown):
        cleaned = cell.replace("`", "").strip()
        for command in leaves:
            pattern = rf"^(?:(?:musectl|mctl)\s+)?{re.escape(command)}(?:$|\s|\()"
            if re.match(pattern, cleaned):
                found.add(command)
    return found


def check_live_record(version: str, docs_dir: Path, leaves: set[str]) -> list[str]:
    """Return failure messages for ``version``; empty when the gate passes."""
    if not is_final_version(version):
        return []
    record = docs_dir / f"LIVE_VERIFICATION_v{version}.md"
    if not record.is_file():
        return [f"missing live verification record: {record.name}"]
    covered = commands_in_results_table(record.read_text(encoding="utf-8"), leaves)
    missing = sorted(leaves - covered)
    if missing:
        names = ", ".join(missing)
        return [f"{record.name} Results table is missing leaf commands: {names}"]
    return []


def test_current_package_version_satisfies_live_record_gate() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    leaves = set(leaf_commands(build_parser()))
    failures = check_live_record(version, DOCS, leaves)
    assert not failures, "; ".join(failures)


@pytest.mark.parametrize("version", ["0.2.0rc1", "0.2.0a1", "0.2.0b2", "0.2.0.dev0"])
def test_prerelease_versions_are_exempt(tmp_path: Path, version: str) -> None:
    leaves = set(leaf_commands(build_parser()))
    assert not is_final_version(version)
    assert check_live_record(version, tmp_path, leaves) == []


def test_final_version_fails_when_record_is_missing(tmp_path: Path) -> None:
    leaves = set(leaf_commands(build_parser()))
    failures = check_live_record("0.2.0", tmp_path, leaves)
    assert failures == ["missing live verification record: LIVE_VERIFICATION_v0.2.0.md"]


def test_final_version_fails_when_results_table_is_incomplete(tmp_path: Path) -> None:
    leaves = set(leaf_commands(build_parser()))
    record = tmp_path / "LIVE_VERIFICATION_v0.2.0.md"
    record.write_text(
        "# Live verification - v0.2.0\n\n"
        "## Results\n\n"
        "| Command | Runs | Seconds | Result |\n"
        "|---|---|---|---|\n"
        "| `voice tts` (one voice) | 3 | 17-21 | MP3 |\n"
        "| `image t2i` | 3 | 20-24 | WebP |\n\n"
        "## Release smoke\n\n"
        "Prose mentions auth login, auth status, auth logout, credits, docs, "
        "image i2i, video t2v, video i2v and video r2v, which must not count.\n",
        encoding="utf-8",
    )
    failures = check_live_record("0.2.0", tmp_path, leaves)
    assert len(failures) == 1
    for missing in (
        "auth login",
        "auth logout",
        "auth status",
        "credits",
        "docs",
        "image i2i",
        "video i2v",
        "video r2v",
        "video t2v",
    ):
        assert missing in failures[0]
    assert "voice tts" not in failures[0]
    assert "image t2i" not in failures[0]


def test_pending_rows_do_not_count_as_results(tmp_path: Path) -> None:
    (tmp_path / "LIVE_VERIFICATION_v0.2.0.md").write_text(
        "## Results\n\n| Command | Seconds | Result |\n|---|---|---|\n"
        "| `voice tts` | Pending | Pending |\n",
        encoding="utf-8",
    )
    failures = check_live_record("0.2.0", tmp_path, {"voice tts"})
    assert failures
    assert "voice tts" in failures[0]


def test_final_version_gate_uses_supplied_record_fixture(tmp_path: Path) -> None:
    leaves = set(leaf_commands(build_parser()))
    rows = "\n".join(f"| `{cmd}` | 1 | 1 | ok |" for cmd in sorted(leaves))
    (tmp_path / "LIVE_VERIFICATION_v0.2.0.md").write_text(
        "## Results\n| Command | Runs | Seconds | Result |\n|---|---|---|---|\n"
        f"{rows}\n",
        encoding="utf-8",
    )
    assert check_live_record("0.2.0", tmp_path, leaves) == []


def test_final_version_passes_when_every_leaf_command_has_a_row(tmp_path: Path) -> None:
    leaves = set(leaf_commands(build_parser()))
    rows = "\n".join(f"| `{cmd}` | 1 | 1 | ok |" for cmd in sorted(leaves))
    record = tmp_path / "LIVE_VERIFICATION_v1.0.0.md"
    record.write_text(
        "# Live verification - v1.0.0\n\n"
        "## Results\n\n"
        "| Command | Runs | Seconds | Result |\n"
        "|---|---|---|---|\n"
        f"{rows}\n",
        encoding="utf-8",
    )
    assert check_live_record("1.0.0", tmp_path, leaves) == []
