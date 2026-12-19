"""The security policy, the issue forms and the recorded decisions stay in step."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from musectl.domain.transport import CAPABILITY_TABLE, Capability

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"
ADVISORY = "https://github.com/ffroliva/musectl/security/advisories/new"
NEVER_ATTACH = (
    "Never attach `session.json`, cookies, HAR captures, screenshots of a signed-in "
    "page or anything from `~/.musectl`."
)


def _text(path: str) -> str:
    """The file with its line wrapping undone; a missing file fails the assertion."""
    file = ROOT / path
    assert file.is_file(), f"{path} is missing"
    return " ".join(file.read_text(encoding="utf-8").split())


@pytest.mark.parametrize(
    "path",
    [
        "CONTRIBUTING.md",
        "SECURITY.md",
        "docs/SECURITY.md",
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
    ],
)
def test_every_reporting_place_carries_the_same_warning(path: str) -> None:
    assert NEVER_ATTACH in _text(path)


@pytest.mark.parametrize(
    "field", ["install", "command", "exit_code", "problem", "os", "version"]
)
def test_the_bug_form_requires_an_answer_for(field: str) -> None:
    path = TEMPLATES / "bug_report.yml"
    assert path.is_file(), "bug_report.yml is missing"
    blocks = re.split(r"^  - type: ", path.read_text("utf-8"), flags=re.MULTILINE)
    found = [b for b in blocks if f"\n    id: {field}\n" in b]
    assert len(found) == 1, field
    assert "required: true" in found[0], field


def test_the_bug_form_has_a_required_redaction_checkbox() -> None:
    form = _text(".github/ISSUE_TEMPLATE/bug_report.yml")
    box = form.split("- type: checkboxes", 1)[-1]
    assert "id: redaction" in box
    assert "required: true" in box


def test_blank_issues_are_off_and_security_reports_go_to_the_advisory_form() -> None:
    config = _text(".github/ISSUE_TEMPLATE/config.yml")
    assert "blank_issues_enabled: false" in config
    assert ADVISORY in config


def test_the_root_policy_names_the_private_channel_and_the_threat_model() -> None:
    policy = _text("SECURITY.md")
    assert ADVISORY in policy
    assert "](docs/SECURITY.md)" in policy
    assert "## Supported versions" in policy


def test_contributing_links_the_issue_forms() -> None:
    chooser = "https://github.com/ffroliva/musectl/issues/new/choose"
    assert f"]({chooser})" in _text("CONTRIBUTING.md")


def test_the_read_transport_decision_matches_the_capability_table() -> None:
    page = (ROOT / "docs" / "ARCHITECTURE.md").read_text("utf-8")
    section = page.partition("\n## Read transport\n")[2].partition("\n## ")[0]
    rows = dict(
        re.findall(r"^\| [^|]+ \| `([a-z-]+)` \| ([^|]+) \|$", section, re.MULTILINE)
    )
    reads = (
        Capability.LIST_CONVERSATIONS,
        Capability.LIST_VOICES,
        Capability.READ_USAGE,
    )
    assert {name: engines.lower() for name, engines in rows.items()} == {
        read.value: ", ".join(CAPABILITY_TABLE[read]) for read in reads
    }
    assert "https://github.com/ffroliva/musectl/issues/46" in section
