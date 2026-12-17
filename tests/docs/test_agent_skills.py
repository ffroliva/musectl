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
