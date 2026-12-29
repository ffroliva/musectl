"""Build configuration and packaging hook invariants."""

from __future__ import annotations

import re
import runpy
import sys
import tomllib
import types
from pathlib import Path
from typing import Any

import pytest

from musectl import demo

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_SDIST_ONLY_INCLUDE = [
    "src",
    "tests",
    "docs",
    "schemas",
    "hatch_build.py",
    "README.md",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "uv.lock",
]


def _load_hook(monkeypatch: pytest.MonkeyPatch) -> type[Any]:
    names = ["hatchling", "builders", "hooks", "plugin", "interface"]
    for end in range(1, len(names) + 1):
        name = ".".join(names[:end])
        module = types.ModuleType(name)
        module.__dict__["BuildHookInterface"] = object
        monkeypatch.setitem(sys.modules, name, module)
    return runpy.run_path(str(ROOT / "hatch_build.py"))["DocsBuildHook"]


def test_wheel_hook_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hook_cls = _load_hook(monkeypatch)
    docs = tmp_path / "docs"
    (docs / "reference").mkdir(parents=True)
    (docs / "okf").mkdir(parents=True)
    index_md = docs / "INDEX.md"
    usage_md = docs / "USAGE.md"
    index_md.write_text("# Index\n", encoding="utf-8")
    usage_md.write_text("# Usage\n", encoding="utf-8")
    voice_list_md = docs / "reference" / "voice-list.md"
    (docs / "notes.txt").write_text("ignored\n", encoding="utf-8")
    voice_list_md.write_text("# Voices\n", encoding="utf-8")
    (docs / "okf" / "note.md").write_text("ignored\n", encoding="utf-8")

    hook = hook_cls()
    hook.root = str(tmp_path)
    build_data: dict[str, Any] = {"force_include": {}}
    hook.initialize("standard", build_data)
    assert build_data["force_include"] == {
        str(index_md): "musectl/_docs/INDEX.md",
        str(usage_md): "musectl/_docs/USAGE.md",
        str(voice_list_md): "musectl/_docs/reference/voice-list.md",
        **{
            str(docs / "assets" / sample.file): f"musectl/_samples/{sample.file}"
            for sample in demo.SAMPLES.values()
        },
    }

    editable_data: dict[str, Any] = {"force_include": {}}
    hook.initialize("editable", editable_data)
    assert editable_data["force_include"] == {}

    empty_root = tmp_path / "empty"
    (empty_root / "docs").mkdir(parents=True)
    hook.root = str(empty_root)
    with pytest.raises(ValueError, match=r"no docs/\*\.md pages"):
        hook.initialize("standard", {"force_include": {}})


def test_sdist_allow_list_exact() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    sdist = pyproject["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert "include" not in sdist
    assert sdist["only-include"] == EXPECTED_SDIST_ONLY_INCLUDE
    missing = [entry for entry in sdist["only-include"] if not (ROOT / entry).exists()]
    assert not missing, missing


def test_licence_files_are_in_the_distributions() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["license-files"] == [
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
    ]


def test_playwright_pin_exact() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = [
        dep
        for dep in pyproject["project"]["dependencies"]
        if dep.lower().startswith("playwright")
    ]
    assert len(deps) == 1, deps
    match = re.fullmatch(r"playwright==(\d+\.\d+\.\d+)", deps[0])
    assert match, f"playwright must be pinned with ==: {deps[0]}"
    pinned = match.group(1)

    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = lock["package"]
    pw_entries = [pkg for pkg in packages if pkg["name"] == "playwright"]
    assert len(pw_entries) == 1
    assert pw_entries[0]["version"] == pinned

    muse_entries = [pkg for pkg in packages if pkg["name"] == "musectl"]
    assert len(muse_entries) == 1
    requires = [
        req
        for req in muse_entries[0]["metadata"]["requires-dist"]
        if req["name"] == "playwright"
    ]
    assert requires == [{"name": "playwright", "specifier": f"=={pinned}"}]
