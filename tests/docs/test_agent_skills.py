"""The project skills are reachable from every harness and written for this project."""

from __future__ import annotations

import importlib.util
import re
import tomllib
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SKILLS = sorted(p.parent.name for p in ROOT.glob("skills/*/SKILL.md"))


def _generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "generate_skill_wrappers", ROOT / "scripts/ci/generate_skill_wrappers.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# A backticked repository file: under a source folder, or an upper-case root page.
NAMED_FILE = (
    r"`((?:(?:skills|scripts|tests|docs|\.github)/[\w./-]+|[A-Z_]+)\.(?:md|py|yml))"
    r"(?:#[\w-]+)?`"
)


def test_every_harness_pointer_is_current() -> None:
    assert SKILLS
    assert _generator().stale() == []


def test_gemini_pointers_are_valid_toml() -> None:
    for path in ROOT.glob(".gemini/commands/musectl/*.toml"):
        assert set(tomllib.loads(path.read_text("utf-8"))) == {"description", "prompt"}


def test_every_skill_is_listed_for_routing() -> None:
    for page in ("AGENTS.md", "skills/README.md"):
        text = (ROOT / page).read_text("utf-8")
        missing = [
            name
            for name in SKILLS
            if f"skills/{name}/SKILL.md" not in text
            and f"({name}/SKILL.md)" not in text
        ]
        assert not missing, f"{page}: {missing}"


def test_skills_name_only_files_that_exist() -> None:
    for name in SKILLS:
        text = (ROOT / "skills" / name / "SKILL.md").read_text("utf-8")
        assert text.isascii(), name
        for rel in re.findall(NAMED_FILE, text):
            if "vX.Y.Z" not in rel:  # a release placeholder
                assert (ROOT / rel).is_file(), f"{name}: {rel}"


def test_no_text_is_left_over_from_another_project() -> None:
    foreign = re.compile(r"gflow|\bFlow\b|\bVeo\b|\bcredits/|reCAPTCHA")
    for name in SKILLS:
        text = (ROOT / "skills" / name / "SKILL.md").read_text("utf-8")
        assert not foreign.search(text), name


def _gate_rows() -> list[tuple[str, str]]:
    workflow = _workflow()
    assert "## Gates" in workflow, "the workflow skill has no gate table"
    table = workflow.split("## Gates", 1)[1].split("\n## ", 1)[0]
    row = r"^\|(?![ \t]*(?:Gate[ \t]*\||:?-))[ \t]*([^|\n]+?)[ \t]*\|(.*)$"
    return re.findall(row, table, re.MULTILINE)


def test_a_security_defect_is_never_filed_as_a_public_follow_up() -> None:
    assert "docs/SECURITY.md" in dict(_gate_rows())["Follow-ups filed"]


def test_the_delivery_record_form_keeps_security_defects_out() -> None:
    form = (ROOT / ".github/pull_request_template.md").read_text("utf-8")
    assert "docs/SECURITY.md" in form


def test_the_pull_request_template_records_every_workflow_gate() -> None:
    gates = [gate for gate, _ in _gate_rows()]
    assert gates
    template = ROOT / ".github/pull_request_template.md"
    assert template.is_file(), "no pull request template records the gates"
    boxes = re.findall(r"^- \[ \] ([^:\n]+)", template.read_text("utf-8"), re.MULTILINE)
    assert boxes == gates


def _workflow() -> str:
    return (ROOT / "skills/workflow/SKILL.md").read_text("utf-8")


def test_the_workflow_gathers_context_before_it_picks_a_lane() -> None:
    text = _workflow()
    assert "\n## Context\n" in text
    assert text.index("\n## Context\n") < text.index("\n## Route\n")


def test_the_workflow_states_how_command_evidence_is_written() -> None:
    text = _workflow()
    assert "`measured: <command> -> <result>`" in text
    assert "`not measured`" in text


def test_posted_evidence_follows_the_one_redaction_rule() -> None:
    assert "`CONTRIBUTING.md#reporting-a-problem`" in _workflow()
    rule = (ROOT / "CONTRIBUTING.md").read_text("utf-8")
    rule = rule.split("## Reporting a problem", 1)[1].split("\n## ", 1)[0]
    for private in ("local paths", "private prompts", "reply", "titles", "links"):
        assert private in rule, private
