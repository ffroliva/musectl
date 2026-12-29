"""Guard that the tracked tree carries no internal paths, notes or real-account figures."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
MKDOCS_YML = ROOT / "website" / "mkdocs.yml"

# Top-level docs/*.md pages deliberately omitted from website/mkdocs.yml nav, with reasons.
OMITTED_FROM_NAV: dict[str, str] = {
    "TESTING.md": (
        "Contributor test-tier and release-gate reference, linked from "
        "DEVELOPMENT.md and INDEX.md rather than the main site sidebar."
    ),
}

# Built from parts so this test file does not match its own patterns.
_WIN_USER = r"[A-Za-z]:\\" + "Use" + "rs" + r"\\"
_MAC_USER = "/" + "Use" + "rs" + "/[a-z]"
_LINUX_USER = "/" + "ho" + "me" + "/[a-z]"
_INVITE = "has_redeemed_" + "invite_code"
_TOPUP_RAW = "120" + r"[_,]?" + "000" + r"[_,]?" + "000"
_TOPUP_LABEL = "3B " + "tokens left"
_RESET_TS = "17975" + "17234"

_FORBIDDEN: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("windows-user-path", re.compile(_WIN_USER)),
    ("macos-user-path", re.compile(_MAC_USER)),
    ("linux-user-path", re.compile(_LINUX_USER)),
    ("invite-flag", re.compile(re.escape(_INVITE))),
    ("captured-topup-balance", re.compile(_TOPUP_RAW)),
    ("captured-topup-label", re.compile(re.escape(_TOPUP_LABEL))),
    ("captured-reset-timestamp", re.compile(re.escape(_RESET_TS))),
)

_ALLOWED_DOCS_SUBDIRS = frozenset(
    {"reference", "okf", "assets", "stylesheets", "javascripts"}
)
# Served by MkDocs at the documentation site root (/llms.txt).
_ALLOWED_DOCS_FILES = frozenset(
    {"docs/llms.txt", "docs/install.sh", "docs/install.ps1"}
)


def _tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
        encoding="utf-8",
    ).stdout
    return [name for name in out.split("\0") if name]


def _is_allowed_docs_path(rel_posix: str) -> bool:
    if rel_posix in _ALLOWED_DOCS_FILES:
        return True
    parts = rel_posix.split("/")
    if len(parts) == 2 and parts[1].endswith(".md"):
        return True
    return len(parts) >= 3 and parts[1] in _ALLOWED_DOCS_SUBDIRS


def test_tracked_tree_has_no_internal_markers() -> None:
    tracked = _tracked_files()
    assert tracked

    problems: list[str] = [
        f"{rel}: unexpected path under docs/"
        for rel in tracked
        if rel.startswith("docs/") and not _is_allowed_docs_path(rel)
    ]

    for rel in tracked:
        path = ROOT / rel
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if b"\x00" in raw:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in _FORBIDDEN:
                if pattern.search(line):
                    problems.append(f"{rel}:{lineno}: {label}")

    assert not problems, "internal markers found in tracked files:\n" + "\n".join(
        problems
    )


def _nav_pages() -> set[str]:
    yml = MKDOCS_YML.read_text(encoding="utf-8")
    in_nav = False
    pages: set[str] = set()
    for line in yml.splitlines():
        if line == "nav:":
            in_nav = True
            continue
        if in_nav:
            if line and not line[0].isspace():
                break
            match = re.search(r":\s+(\S+\.md)\s*$", line)
            if match:
                pages.add(match.group(1))
    return pages


def test_site_nav_lists_every_public_page() -> None:
    nav_pages = _nav_pages()
    assert nav_pages, "no pages parsed from website/mkdocs.yml nav"

    top_level = {p.name for p in DOCS.glob("*.md")}
    assert top_level

    for page, reason in OMITTED_FROM_NAV.items():
        assert reason.strip(), f"missing omission reason for {page}"
        assert page in top_level, f"stale OMITTED_FROM_NAV entry: {page}"
        assert page not in nav_pages, f"{page} is in nav and in OMITTED_FROM_NAV"

    missing_targets = sorted(p for p in nav_pages if not (DOCS / p).is_file())
    assert not missing_targets, f"nav targets missing under docs/: {missing_targets}"

    unlisted = sorted(top_level - nav_pages - set(OMITTED_FROM_NAV))
    assert not unlisted, (
        "public docs/*.md pages missing from website/mkdocs.yml nav "
        f"(add to nav or OMITTED_FROM_NAV with a reason): {unlisted}"
    )
