"""The security policy, the issue forms and the recorded decisions stay in step."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from musectl.domain.transport import CAPABILITY_TABLE, Capability

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"
ADVISORY = "https://github.com/ffroliva/musectl/security/advisories/new"
NEVER_ATTACH = (
    "Never attach `session.json`, cookies, HAR captures, screenshots of a signed-in "
    "page or anything from the musectl home (`~/.musectl` or `MUSECTL_HOME`)."
)
CHOOSER = "https://github.com/ffroliva/musectl/issues/new/choose"
ALSO_REMOVE = (
    "conversation and media links",
    "account emails and balances",
    "private prompt text",
    "local paths",
    "OS user name",
    "reply text",
    "conversation titles and IDs",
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
        "DISCLAIMER.md",
        "SECURITY.md",
        "docs/SECURITY.md",
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/ISSUE_TEMPLATE/other.yml",
    ],
)
def test_every_reporting_place_carries_the_same_warning(path: str) -> None:
    assert NEVER_ATTACH in _text(path)


@pytest.mark.parametrize(
    "field", ["install", "command", "exit_code", "problem", "os", "version"]
)
def test_the_bug_form_requires_an_answer_for(field: str) -> None:
    assert "required: true" in _field(field), field


def _field(field: str) -> str:
    """The one block of the bug form with this id."""
    path = TEMPLATES / "bug_report.yml"
    assert path.is_file(), "bug_report.yml is missing"
    blocks = re.split(r"^  - type: ", path.read_text("utf-8"), flags=re.MULTILINE)
    found = [b for b in blocks if f"\n    id: {field}\n" in b]
    assert len(found) == 1, field
    return " ".join(found[0].split())


@pytest.mark.parametrize("term", ALSO_REMOVE)
@pytest.mark.parametrize("field", ["command", "problem", "redaction"])
def test_the_bug_form_says_what_to_remove(field: str, term: str) -> None:
    assert term in _field(field)


@pytest.mark.parametrize("term", ALSO_REMOVE)
@pytest.mark.parametrize(
    "path",
    [
        "CONTRIBUTING.md",
        "SECURITY.md",
        "docs/SECURITY.md",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/ISSUE_TEMPLATE/other.yml",
    ],
)
def test_the_reporting_pages_say_what_to_remove(path: str, term: str) -> None:
    assert term in _text(path)


@pytest.mark.parametrize("form", ["feature_request.yml", "other.yml"])
def test_the_form_says_what_to_remove_before_its_first_field(form: str) -> None:
    intro = _text(f".github/ISSUE_TEMPLATE/{form}").split("textarea")[0]
    assert all(term in intro for term in ALSO_REMOVE)


def test_the_disclaimer_links_to_what_to_remove() -> None:
    assert "CONTRIBUTING.md#reporting-a-problem)" in _text("DISCLAIMER.md")


@pytest.mark.parametrize(
    ("field", "answer"), [("exit_code", "`0`"), ("problem", '"none"')]
)
def test_a_bug_without_a_failure_can_be_reported(field: str, answer: str) -> None:
    block = _field(field)
    assert "succeeded" in block
    assert answer in block


@pytest.mark.parametrize("source", ["uvx musectl --version", ".mcpb"])
def test_the_bug_form_says_where_to_find_the_version(source: str) -> None:
    assert source in _field("version")


def test_the_bug_form_links_the_known_issues_of_the_release() -> None:
    form = _text(".github/ISSUE_TEMPLATE/bug_report.yml")
    assert "/blob/main/KNOWN_ISSUES.md" in form
    assert "/blob/develop/" not in form


@pytest.mark.parametrize("name", ["bug_report", "other"])
def test_the_form_has_a_required_redaction_checkbox(name: str) -> None:
    form = _text(f".github/ISSUE_TEMPLATE/{name}.yml")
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


@pytest.mark.parametrize("path", ["CONTRIBUTING.md", "DISCLAIMER.md"])
def test_the_page_links_the_issue_forms(path: str) -> None:
    assert f"]({CHOOSER})" in _text(path)


@pytest.mark.parametrize("path", ["AGENTS.md", "docs/ARCHITECTURE.md"])
def test_the_page_names_every_runtime_dependency(path: str) -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    names = [re.split(r"[^\w-]", spec)[0] for spec in project["dependencies"]]
    page = _text(path).lower()
    count = {4: "four"}[len(names)]
    assert f"{count} runtime dependencies" in page
    assert [name for name in names if name not in page] == []


def test_the_folder_layout_lists_the_transport_module() -> None:
    layout = _text("docs/ARCHITECTURE.md").partition("## Folder layout")[2]
    assert "transport.py" in layout.partition("## Sign-in")[0]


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
    assert "(okf/006-usage-and-token-balance.md)" in section
    assert "outside the browser" in " ".join(section.split())


def test_ci_validates_every_issue_form_against_the_github_schema() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    assert "--builtin-schema vendor.github-issue-config" in workflow
    assert "--builtin-schema vendor.github-issue-forms" in workflow
    unchecked = [
        form.name
        for form in sorted(TEMPLATES.glob("*.yml"))
        if f".github/ISSUE_TEMPLATE/{form.name}" not in workflow
    ]
    assert unchecked == []


def test_each_ci_step_token_stays_with_the_step_that_uses_it() -> None:
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    steps = workflow.split("\n      - ")
    audit = next(s for s in steps if "zizmor" in s and "run:" in s)
    forms = next(s for s in steps if "check-jsonschema" in s)
    assert "GH_TOKEN" in audit
    assert "GH_TOKEN" not in forms


@pytest.mark.parametrize("path", ["docs/SECURITY.md", "DISCLAIMER.md"])
def test_fixed_bootstrap_user_agent_is_disclosed_with_measured_reason(
    path: str,
) -> None:
    from musectl.adapters.noise.bootstrap import _USER_AGENT

    match = re.search(r"Chrome/(\d+)", _USER_AGENT)
    assert match is not None
    major = match.group(1)
    text = _text(path)
    assert f"Chrome {major}" in text
    assert "User-Agent" in text
    assert "403" in text
    assert "006-usage-and-token-balance.md" in text


def test_security_safe_section_states_copied_session_scope_and_logout_limit() -> None:
    page = (ROOT / "docs" / "SECURITY.md").read_text("utf-8")
    section = page.split("\n## Is musectl safe to use?\n", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(section.split())
    assert "whole Muse account" in flat
    assert "not only" in flat
    assert "auth logout" in flat
    assert "does not revoke" in flat


def test_security_page_documents_release_attestation_verification() -> None:
    # The newest final release: a version in development has no wheel to verify.
    changelog = (ROOT / "CHANGELOG.md").read_text("utf-8")
    released = re.search(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
    assert released
    version = released[1]
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text("utf-8")
    assert "attestations: true" in workflow

    page = (ROOT / "docs" / "SECURITY.md").read_text("utf-8")
    assert "\n## Verify a release\n" in page
    section = page.split("\n## Verify a release\n", 1)[1].split("\n## ", 1)[0]
    assert "uvx pypi-attestations verify pypi" in section
    assert "--repository https://github.com/ffroliva/musectl" in section
    assert f"pypi:musectl-{version}-py3-none-any.whl" in section
