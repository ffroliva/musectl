"""Keeps the documentation true: links, problem types, commands, version, examples."""

from __future__ import annotations

import argparse
import re
import runpy
import shlex
import subprocess
import sys
import tomllib
import types
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

from musectl.domain.problem import ALL_KINDS

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
# Fences in these languages hold commands; "text" holds trees and output.
SHELL_FENCES = ("", "sh", "bash", "shell", "console", "powershell")
_FENCE = re.compile(r"^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```", re.MULTILINE | re.DOTALL)
_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_relative_links_resolve() -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.md"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
        encoding="utf-8",
    ).stdout
    files = [ROOT / name for name in listed.split("\0") if name]
    files = [f for f in files if f.parent == ROOT or f.is_relative_to(DOCS)]
    assert files
    broken = []
    for source in files:
        prose = _FENCE.sub("", _read(source))
        for target in _LINK.findall(re.sub(r"`[^`\n]*`", "", prose)):
            if re.match(r"[a-z][a-z0-9+.-]*:|#", target, re.IGNORECASE):
                continue
            if not (source.parent / unquote(target.split("#")[0])).exists():
                broken.append(f"{source.relative_to(ROOT)}: {target}")
    assert not broken


def test_every_problem_kind_is_documented_with_its_exit_code() -> None:
    parts = re.split(
        r"^## (\S+)[ \t]*$", _read(DOCS / "problems.md"), flags=re.MULTILINE
    )
    sections = dict(zip(parts[1::2], parts[2::2], strict=False))
    for kind in ALL_KINDS:
        assert kind.slug in sections, f"no heading for {kind.slug}"
        found = re.search(r"\*\*Exit:\*\* (\d+)", sections[kind.slug])
        assert found, kind.slug
        assert int(found[1]) == kind.exit_code, kind.slug


def _parser() -> argparse.ArgumentParser:
    # Imported here so that the other tests do not depend on it.
    from musectl.cli import build_parser

    return build_parser()


def _walk(
    parser: argparse.ArgumentParser, path: str
) -> Iterator[tuple[str, argparse.ArgumentParser]]:
    yield path, parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from _walk(child, f"{path} {name}")


def test_every_generation_exit_code_list_names_quota_exhausted() -> None:
    usage = _read(DOCS / "USAGE.md")
    for command in ("voice tts", "image t2i", "video t2v"):
        section = usage.split(f"## `musectl {command}`", 1)[1]
        codes = section.split("**Exit codes:**", 1)[1].split(".", 1)[0]
        assert "47" in codes, command
    skill = _read(ROOT / "plugins" / "musectl" / "skills" / "musectl" / "SKILL.md")
    assert "47 " in skill


def test_usage_exit_codes_note_says_scripts_read_problem_type_for_exit_43() -> None:
    exit_43 = [kind.slug for kind in ALL_KINDS if kind.exit_code == 43]
    assert len(exit_43) > 1
    usage = _read(DOCS / "USAGE.md")
    paragraph = usage.split("**Exit codes.**", 1)[1].split("\n\n", 1)[0]
    flat = " ".join(paragraph.split())
    assert "43" in flat
    assert "problem `type`" in flat
    assert "scripts" in flat.lower()


def test_usage_names_every_command_and_option() -> None:
    usage = _read(DOCS / "USAGE.md")
    missing = []
    for path, parser in _walk(_parser(), "musectl"):
        names = [path]
        for action in parser._actions:
            names += [o for o in action.option_strings if o.startswith("--")]
        for name in names:
            if not re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", usage):
                missing.append(f"{path}: {name}")
    assert not missing


def test_the_wheel_ships_the_pages_and_the_voice_list(monkeypatch) -> None:
    # hatchling is a build requirement only, so its hook interface is stood in for.
    names = ["hatchling", "builders", "hooks", "plugin", "interface"]
    for end in range(1, len(names) + 1):
        name = ".".join(names[:end])
        module = types.ModuleType(name)
        module.__dict__["BuildHookInterface"] = object
        monkeypatch.setitem(sys.modules, name, module)
    hook = runpy.run_path(str(ROOT / "hatch_build.py"))["DocsBuildHook"]()
    hook.root = str(ROOT)
    build_data: dict = {"force_include": {}}

    hook.initialize("standard", build_data)

    shipped = set(build_data["force_include"].values())
    assert "musectl/_docs/USAGE.md" in shipped
    assert "musectl/_docs/reference/voice-list.md" in shipped


def test_the_commands_are_musectl_and_its_short_alias() -> None:
    project = tomllib.loads(_read(ROOT / "pyproject.toml"))["project"]
    assert project["scripts"] == dict.fromkeys(("musectl", "mctl"), "musectl.cli:main")


def test_changelog_top_release_is_the_package_version() -> None:
    project = tomllib.loads(_read(ROOT / "pyproject.toml"))["project"]
    released = re.search(
        r"^## \[?v?(\d+\.\d+\.\d+(?:rc\d+)?)",
        _read(ROOT / "CHANGELOG.md"),
        re.MULTILINE,
    )
    assert released
    assert released[1] == project["version"]


def test_disclaimer_version_matches_package_version() -> None:
    project = tomllib.loads(_read(ROOT / "pyproject.toml"))["project"]
    found = re.search(
        r"^_Last updated: version (\d+\.\d+\.\d+(?:rc\d+)?)\._$",
        _read(ROOT / "DISCLAIMER.md"),
        re.MULTILINE,
    )
    assert found
    assert found[1] == project["version"]


def _command_lines(path: Path) -> Iterator[list[str]]:
    for language, body in _FENCE.findall(_read(path)):
        if language.strip().lower() not in SHELL_FENCES:
            continue
        for line in re.sub(r"[\\`]\r?\n", " ", body).splitlines():
            line = re.sub(r"^\s*(\$ |PS> )?(uv run )?", "", line)
            if not re.match(r"(musectl|mctl)(\s|$)", line):
                continue
            words = shlex.split(line, comments=True)[1:]
            for end, word in enumerate(words):
                if word in {"|", "||", "&&", ";", ">", "2>"}:
                    words = words[:end]
                    break
            yield words


def test_documented_command_lines_parse() -> None:
    parser = _parser()
    bad = []
    count = 0
    for path in [ROOT / "README.md", *sorted(DOCS.glob("*.md"))]:
        for words in _command_lines(path):
            count += 1
            try:
                parser.parse_args(words)
            except SystemExit as exc:  # --help and --version exit 0
                if exc.code:
                    bad.append(f"{path.name}: {shlex.join(words)}")
            except Exception as exc:  # noqa: BLE001 - the parser's usage error
                bad.append(f"{path.name}: {shlex.join(words)}: {exc}")
    assert count
    assert not bad, bad


def test_pages_are_ascii_so_a_windows_pipe_can_print_them() -> None:
    pages = [*DOCS.glob("*.md"), *DOCS.glob("reference/*.md")]
    bad = [p.name for p in pages if not p.read_text("utf-8").isascii()]
    assert not bad, bad


def test_every_browser_install_command_names_the_pinned_playwright() -> None:
    pinned = re.search(r'"playwright==([\d.]+)"', _read(ROOT / "pyproject.toml"))
    assert pinned
    problem = ROOT / "src/musectl/domain/problem.py"
    files = [ROOT / "README.md", ROOT / "llms.txt", problem, *DOCS.glob("*.md")]
    named = re.compile(r"playwright==(\d+\.\d+\.\d+)")
    found = {v for file in files for v in named.findall(_read(file))}
    assert found == {pinned[1]}
    ranged = [f.name for f in DOCS.glob("*.md") if ">=1.66" in _read(f)]
    assert not ranged, ranged


def test_the_source_archive_keeps_every_page_the_wheel_ships() -> None:
    project = tomllib.loads(_read(ROOT / "pyproject.toml"))
    sdist = project["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert not {"/docs", "/docs/reference"} & set(sdist["exclude"])


def test_authentication_exit_3_causes_include_a_slow_page() -> None:
    section = _read(DOCS / "AUTHENTICATION.md").split("\n## Session expiry\n")[1]
    section = section.split("\n## ")[0].lower()
    assert "exit 3" in section
    assert "slow" in section


# One "- " bullet together with its wrapped continuation lines.
_BULLET = re.compile(r"^- .*(?:\n[ \t]+\S.*)*", re.MULTILINE)
_ISSUE = re.compile(r"#(\d+)")
_ISSUE_FIELD = re.compile(r"^- \*\*Issue:\*\* (?:none|#\d+(?:, #\d+)*)$", re.MULTILINE)
_STATUS = re.compile(
    r"Open(?:, by design)?|Mitigated|Resolved, unreleased"
    r"|Resolved in \d+\.\d+\.\d+(?:rc\d+)?"
)
# "(part of #38)" marks a Fixed bullet that leaves the issue open.
_PARTIAL = re.compile(r"part of \[?#\d+")
_FIXED_LENGTH = re.compile(
    r"\balways \d+[ -]?s(?:ec(?:ond)?s?)?\b"
    r"|\bclips?\b.{0,120}?\b(?:is|are) \d+[ -]?s(?:ec(?:ond)?s?)?\b",
    re.IGNORECASE,
)
# The usual clip length, unless the words before it say that it is not fixed.
_TEN_SECONDS = re.compile(
    r"(?<!usual )(?<!usually )(?<!than )(?<![<.])\b10[ -]?s(?:ec(?:ond)?s?)?\b",
    re.IGNORECASE,
)
_CLIP = re.compile(r"clip|video|mp4", re.IGNORECASE)


def _entries(known: str) -> list[tuple[str, str, str]]:
    """Each known issue as (title, status, body)."""
    entries = []
    for part in re.split(r"^### ", known, flags=re.MULTILINE)[1:]:
        title, _, body = part.partition("\n")
        body = re.split(r"^## ", body, flags=re.MULTILINE)[0]
        status = re.search(r"\*\*Status:\*\* ([^\u00b7\n]+)", body)
        entries.append((title, status[1].strip() if status else "", body))
    return entries


def _named(body: str) -> set[str]:
    field = _ISSUE_FIELD.search(body)
    return set(_ISSUE.findall(field[0])) if field else set()


def _fixed_issues(changelog: str) -> set[str]:
    blocks = re.findall(
        r"^### Fixed\n(.*?)(?=^##|\Z)", changelog, re.MULTILINE | re.DOTALL
    )
    bullets = [_PARTIAL.sub("", x) for b in blocks for x in _BULLET.findall(b)]
    return {n for x in bullets for n in _ISSUE.findall(x)}


def unknown_statuses(known: str) -> list[str]:
    return [
        f"{title}: status {status!r}"
        for title, status, _ in _entries(known)
        if not _STATUS.fullmatch(status)
    ]


def unlisted_resolutions(known: str, changelog: str) -> list[str]:
    section = re.search(
        r"^## \[Unreleased\](.*?)(?=^## |\Z)", changelog, re.MULTILINE | re.DOTALL
    )
    listed = set(_ISSUE.findall(section[1])) if section else set()
    bad = []
    for title, status, body in _entries(known):
        if status != "Resolved, unreleased":
            continue
        named = _named(body)
        if not named:
            bad.append(f"{title}: no issue to look up under [Unreleased]")
        bad += [f"{title}: #{n} is not under [Unreleased]" for n in named - listed]
    return bad


def unreleased_resolutions(known: str, changelog: str) -> list[str]:
    released = set(re.findall(r"^## \[([^\]]+)\]", changelog, re.MULTILINE))
    return [
        f"{title}: no changelog section {found[1]}"
        for title, status, _ in _entries(known)
        if (found := re.match(r"Resolved in (\d+\.\d+\.\d+(?:rc\d+)?)", status))
        and found[1] not in released
    ]


def stale_open_issues(known: str, changelog: str) -> list[str]:
    fixed = _fixed_issues(changelog)
    bad = []
    for title, status, body in _entries(known):
        if not status.startswith("Open"):
            continue
        if not _ISSUE_FIELD.search(body):
            bad.append(f"{title}: no Issue field")
        bad += [f"{title}: #{n} is fixed" for n in sorted(_named(body) & fixed)]
    return bad


def stale_roadmap(roadmap: str, known: str, changelog: str) -> list[str]:
    """Roadmap bullets that name a finished issue, or neither an issue nor none.

    Limit: a bullet marked "(no issue)" passes even when its work is done, because
    nothing links it to a changelog or known-issue entry.
    """
    done = _fixed_issues(changelog)
    for _, status, body in _entries(known):
        if status.startswith("Resolved"):
            done |= _named(body)
    bad = []
    for bullet in _BULLET.findall(roadmap):
        text = " ".join(bullet.split())
        named = set(_ISSUE.findall(text))
        if not named and "(no issue)" not in text:
            bad.append(f"{text}: names no issue")
        bad += [f"{text}: #{n} is done" for n in sorted(named & done)]
    return bad


def fixed_clip_lengths(page: str) -> list[str]:
    """Sentences that give a clip a fixed length. A dot inside a word ends none."""
    return [
        sentence
        for sentence in re.split(r"(?<=\S[.!?])\s+", " ".join(page.split()))
        if _FIXED_LENGTH.search(sentence)
        or (_TEN_SECONDS.search(sentence) and _CLIP.search(sentence))
    ]


def _claim_pages() -> list[Path]:
    # The changelog, the live records and docs/okf state what a past run measured.
    pages = [ROOT / "README.md", ROOT / "llms.txt", ROOT / "KNOWN_ISSUES.md"]
    pages += [ROOT / "ROADMAP.md", DOCS / "llms.txt"]
    pages.append(ROOT / "website" / "overrides" / "main.html")
    pages.append(ROOT / "website" / "hooks.py")
    pages += sorted((ROOT / "src" / "musectl" / "cli").glob("*.py"))
    pages += sorted((DOCS / "javascripts").glob("*.js"))
    pages += sorted((ROOT / "src" / "musectl" / "mcp").glob("*.py"))
    pages += sorted((ROOT / "skills").rglob("*.md"))
    pages += [ROOT / "server.json", ROOT / "mcpb" / "manifest.json"]
    pages.append(ROOT / "pyproject.toml")
    return pages + [
        p for p in DOCS.glob("*.md") if not p.name.startswith("LIVE_VERIFICATION")
    ]


def test_resolved_known_issues_name_a_released_version() -> None:
    known, changelog = _read(ROOT / "KNOWN_ISSUES.md"), _read(ROOT / "CHANGELOG.md")
    assert not unreleased_resolutions(known, changelog)


def test_every_known_issue_has_a_recognised_status() -> None:
    assert not unknown_statuses(_read(ROOT / "KNOWN_ISSUES.md"))


def test_unreleased_resolutions_are_in_the_changelog() -> None:
    known, changelog = _read(ROOT / "KNOWN_ISSUES.md"), _read(ROOT / "CHANGELOG.md")
    assert not unlisted_resolutions(known, changelog)


def test_open_known_issues_are_not_fixed() -> None:
    known, changelog = _read(ROOT / "KNOWN_ISSUES.md"), _read(ROOT / "CHANGELOG.md")
    assert not stale_open_issues(known, changelog)


def test_roadmap_names_only_unfinished_work() -> None:
    pages = ("ROADMAP.md", "KNOWN_ISSUES.md", "CHANGELOG.md")
    assert not stale_roadmap(*(_read(ROOT / name) for name in pages))


def test_no_page_states_a_fixed_clip_length() -> None:
    pages = {str(p.relative_to(ROOT)): _read(p) for p in _claim_pages()}
    bad = {
        name: found
        for name, text in pages.items()
        if (found := fixed_clip_lengths(text))
    }
    assert not bad


_STALE_CHANGELOG = """## [Unreleased]

### Fixed

- The first fix, on a wrapped
  line (#5).
- The second ([#6](https://example.test/issues/6)).

## [1.0.0] - 2026-01-01
"""


def test_a_resolution_in_a_version_without_a_section_is_reported() -> None:
    stale = "### A\n\n- **Status:** Resolved in 9.9.9 \u00b7 **Affected:** x\n"
    assert unreleased_resolutions(stale, _STALE_CHANGELOG)
    assert not unreleased_resolutions(stale.replace("9.9.9", "1.0.0"), _STALE_CHANGELOG)


def test_an_open_entry_for_a_fixed_issue_or_without_one_is_reported() -> None:
    stale = (
        "### A\n\n- **Status:** Open\n- **Issue:** #5\n\n"
        "### B\n\n- **Status:** Open\n- **Issue:** #6\n\n"
        "### C\n\n- **Status:** Open\n"
    )
    assert stale_open_issues(stale, _STALE_CHANGELOG) == [
        "A: #5 is fixed",
        "B: #6 is fixed",
        "C: no Issue field",
    ]


def test_an_unreleased_resolution_missing_from_the_changelog_is_reported() -> None:
    entry = "### {}\n\n- **Status:** Resolved, unreleased\n- **Issue:** {}\n\n"
    known = entry.format("A", "#8") + entry.format("B", "none")
    changelog = _STALE_CHANGELOG + "\n### Fixed\n\n- Older (#8).\n"
    assert unlisted_resolutions(known, changelog) == [
        "A: #8 is not under [Unreleased]",
        "B: no issue to look up under [Unreleased]",
    ]
    assert not unlisted_resolutions(entry.format("C", "#5"), _STALE_CHANGELOG)


def test_a_missing_or_unrecognised_status_is_reported() -> None:
    known = "### A\n\n- **Issue:** #5\n\n### B\n\n- **Status:** Fixed\n"
    assert unknown_statuses(known) == ["A: status ''", "B: status 'Fixed'"]


def test_a_partial_fix_leaves_its_issue_open() -> None:
    changelog = (
        "## [Unreleased]\n\n### Fixed\n\n- Some of it (part of #38).\n"
        "- More (part of [#39](https://example.test/issues/39)). All of this (#40).\n"
    )
    entry = "### A\n\n- **Status:** Open\n- **Issue:** #38, #39, #40\n"
    assert stale_open_issues(entry, changelog) == ["A: #40 is fixed"]


def test_a_finished_or_unnamed_roadmap_bullet_is_reported() -> None:
    known = "### A\n\n- **Status:** Resolved, unreleased\n- **Issue:** #7\n"
    roadmap = "- Fixed already (#5).\n- Resolved already (#7).\n- Nameless.\n"
    assert len(stale_roadmap(roadmap, known, _STALE_CHANGELOG)) == 3
    assert not stale_roadmap("- Open (#8).\n- Other (no issue).\n", known, "")


def test_a_fixed_clip_length_is_reported() -> None:
    for stale in (
        "Video clips are always 10 s.",
        "MP4 H.264 + AAC \u00b7 always 10 s",
        "Every clip from <code>video t2v</code> is\n10 seconds long.",
        "10-second video clips",
        "MP4 H.264 + AAC, 10 s",
        "<code>video r2v</code> guides a 10 s clip",
        "Video clips in H.264 are 10 s.",
        "Clips are always 8 s.",
        "Runs usually take 55 s and give a 10-second video clip.",
        'kind === "video" ? "Auto \\u00b7 10 s" : ""',
    ):
        assert fixed_clip_lengths(stale), stale
    for true in (
        "Without a length, clips are usually 10 s long.",
        "Runs of the usual 10 s clips take 49 to 58 seconds.",
        "Can a video clip be longer or shorter than 10 seconds?",
        "A 2 second request gave a 4 second clip cut to 2 s.",
        "video duration: a coarse bucket (<10s, <1m)",
        "A video is saved. The command waits 10 s.",
    ):
        assert not fixed_clip_lengths(true), true


# Each gate of the release skill, in order, with words its RELEASE.md step holds.
_GATES = (
    ("`changelog`", "[Unreleased]"),
    ("descriptions", "refresh the descriptions"),
    ("`check`", "uv run pytest"),
    ("`live-verify`", "live suite"),
    ("`doc-review`", "git commit -S"),
    ("CI", "gh workflow run ci.yml"),
    ("tag", "git tag -s"),
    ("go-ahead", "go-ahead"),
    ("Publish", "git push origin vX.Y.Z"),
)


def test_the_release_gates_point_at_their_checklist_steps() -> None:
    checklist = _read(ROOT / "RELEASE.md").split("## Release checklist\n")[1]
    parts = re.split(r"^(\d+)\. ", checklist.split("\n## ")[0], flags=re.MULTILINE)
    steps = dict(zip(parts[1::2], parts[2::2], strict=True))
    table = _read(ROOT / "skills" / "release" / "SKILL.md")
    rows = re.findall(r"^\| (\d+) \|([^|]*)\|([^|]*)\|", table, re.MULTILINE)
    assert [int(order) for order, _, _ in rows] == list(range(1, len(_GATES) + 1))
    for (_, gate, cell), (name, words) in zip(rows, _GATES, strict=True):
        assert name in gate, gate
        step = re.search(r"\d+", cell)
        assert step, gate
        assert words in " ".join(steps[step[0]].split()), f"{gate}: step {step[0]}"


def _section(path: Path, heading: str) -> str:
    """The text under ``heading``, up to the next heading of the same level."""
    level = heading.split(" ", 1)[0]
    after = _read(path).split(f"\n{heading}\n", 1)[1]
    return after.split(f"\n{level} ", 1)[0]


def test_the_pages_on_refusals_and_quota_agree() -> None:
    catalog = DOCS / "problems.md"
    pages = {
        "problems.md": _section(catalog, "## no-media")
        + _section(catalog, "## quota-exhausted"),
        "KNOWN_ISSUES.md": _section(
            ROOT / "KNOWN_ISSUES.md",
            "### A refusal has no type of its own, and a used-up plan quota has not been observed",
        ),
        "README.md": _section(
            ROOT / "README.md",
            "### What happens when Muse refuses a prompt or the quota runs out?",
        ),
    }
    facts = ["no-media", "quota-exhausted", "43", "47", "401", "403", "429"]
    facts += ["not been observed", "local page", "SUFFICIENT", "100 %", "locked"]
    missing = [
        (name, fact)
        for name, text in pages.items()
        for fact in facts
        if fact not in " ".join(text.split())
    ]
    assert not missing


def test_the_pages_on_transports_agree() -> None:
    pages = {
        "DISCLAIMER.md": " ".join(
            _section(ROOT / "DISCLAIMER.md", "## Unofficial surfaces").split()
        ),
        "KNOWN_ISSUES.md": " ".join(
            _section(
                ROOT / "KNOWN_ISSUES.md", "### Most commands run on one transport"
            ).split()
        ),
    }
    facts = (
        "browser transport",
        "noise transport",
        "wss://hatch.metaaivm.com/v1/noise",
        "chat send",
        "only `auth status`, `voice tts`, `image t2i` and `video t2v` run on either",
    )
    missing = [
        (name, fact)
        for name, text in pages.items()
        for fact in facts
        if fact not in text.lower()
    ]
    assert not missing
    assert "hatch.metaaivm.com" in _read(ROOT / "README.md")
    assert (
        "with `browser`, only the page is used." not in pages["DISCLAIMER.md"].lower()
    )


def test_the_command_tree_of_the_usage_page_matches_the_parser() -> None:
    tree = _read(DOCS / "USAGE.md").split("\nmusectl [--help]", 1)[1].split("```", 1)[0]
    shown: dict[str, str] = {}
    path = ""
    for line in tree.splitlines()[1:]:
        if entry := re.match(r"((?:[| ]   )*)[|`]-- (\S+)(.*)", line):
            group = " ".join(path.split()[: len(entry[1]) // 4])
            shown.pop(group, None)  # a group, not a command
            path = f"{group} {entry[2]}".strip()
            shown[path] = entry[3]
        else:
            shown[path] += line
    leaves = {
        path.partition(" ")[2]: parser
        for path, parser in _walk(_parser(), "musectl")
        if not any(isinstance(a, argparse._SubParsersAction) for a in parser._actions)
    }
    assert sorted(shown) == sorted(leaves)
    head = tree.splitlines()[0]  # the options that every command takes
    missing = [
        f"{name}: {action.option_strings[-1]}"
        for name, parser in leaves.items()
        for action in parser._actions
        if action.option_strings
        and action.dest != "help"
        and action.help != argparse.SUPPRESS
        and not any(
            re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", head + shown[name])
            for flag in action.option_strings
        )
    ]
    assert missing == []


def test_release_md_covers_develop_check_attestation_sbom_and_withdrawal() -> None:
    release = ROOT / "RELEASE.md"
    setup = " ".join(
        _section(release, "## One-time setup for a new public repository").split()
    )
    assert "on `develop`" in setup
    assert "Lint, types and tests" in setup

    workflow = " ".join(_section(release, "## What the workflow does").split())
    assert "musectl.cdx.json" in workflow
    assert "CycloneDX" in workflow
    assert "uv.lock" in workflow
    assert "attest" in workflow.lower()
    assert "musectl.mcpb" in workflow

    assert "\n## Withdrawing a release\n" in _read(release)
    withdraw = " ".join(_section(release, "## Withdrawing a release").split())
    lower = withdraw.lower()
    assert "yank" in lower
    assert "pinned" in lower
    assert "next version" in lower
    assert "history.db" in withdraw
    assert "schema version" in lower
    assert "refuses" in lower


def test_readme_links_gflow_cli_as_related_project() -> None:
    readme = _read(ROOT / "README.md")
    assert "https://github.com/ffroliva/gflow-cli" in readme
    assert "gflow-cli" in readme
