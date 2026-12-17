"""Write the per-harness pointers to `skills/<name>/SKILL.md`; `--check` reports drift."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WRAPPER_DIRS = (
    ".claude/commands/musectl",
    ".gemini/commands/musectl",
    ".agents/skills",
)


def read_skill(path: Path) -> tuple[str, str]:
    """Return the name and one-line description from a skill's front matter."""
    match = re.match(
        r"---\nname: (\S+)\ndescription: (.+)\n---\n", path.read_text(encoding="utf-8")
    )
    if not match or match[1] != path.parent.name:
        raise ValueError(
            f"{path}: front matter needs `name` (the folder) then `description`"
        )
    return match[1], match[2]


def wrappers(root: Path = ROOT) -> dict[str, str]:
    """Map every pointer's repository path to its content."""
    files: dict[str, str] = {}
    for source in sorted(root.glob("skills/*/SKILL.md")):
        name, description = read_skill(source)
        quoted = json.dumps(description)  # a valid YAML and TOML basic string
        follow = (
            f"Read `skills/{name}/SKILL.md` from the repository root and follow it. "
            "It is a file to read, not a registered skill to invoke."
        )
        files[f".claude/commands/musectl/{name}.md"] = (
            f"---\ndescription: {quoted}\n---\n\n{follow}\n\nArguments: $ARGUMENTS\n"
        )
        files[f".gemini/commands/musectl/{name}.toml"] = (
            f'description = {quoted}\nprompt = "{follow} Arguments: {{{{args}}}}"\n'
        )
        # Codex and Antigravity; the skill standard allows no colon in a name.
        files[f".agents/skills/musectl-{name}/SKILL.md"] = (
            f"---\nname: musectl-{name}\ndescription: {quoted}\n---\n\n{follow}\n"
        )
    return files


def stale(root: Path = ROOT) -> list[str]:
    """Pointers that are missing, differ, or have no skill behind them."""
    expected = wrappers(root)
    wrong = [
        rel
        for rel, content in expected.items()
        if not (root / rel).is_file()
        or (root / rel).read_text(encoding="utf-8") != content
    ]
    for folder in WRAPPER_DIRS:
        for path in (root / folder).rglob("*"):
            rel = path.relative_to(root).as_posix()
            ours = folder != ".agents/skills" or rel.startswith(f"{folder}/musectl-")
            if path.is_file() and ours and rel not in expected:
                wrong.append(rel)
    return sorted(wrong)


def main(argv: list[str]) -> int:
    if "--check" in argv:
        wrong = stale()
        for rel in wrong:
            print(f"out of date: {rel}")
        return 1 if wrong else 0
    expected = wrappers()
    for rel in set(stale()) - set(expected):
        (ROOT / rel).unlink()
        if not any((ROOT / rel).parent.iterdir()):
            (ROOT / rel).parent.rmdir()
    for rel, content in expected.items():
        (ROOT / rel).parent.mkdir(parents=True, exist_ok=True)
        (ROOT / rel).write_text(content, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
