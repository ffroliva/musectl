"""Generate the version-specific capability summary from release artifacts.

    python scripts/release/capability_summary.py           # rewrite the outputs
    python scripts/release/capability_summary.py --check   # fail when they drift

The inputs are the files a release already ships or publishes: ``pyproject.toml``,
``server.json``, the bundle and plugin manifests, ``glama.json``, ``smithery.yaml``,
``CHANGELOG.md``, the live verification records and ``docs/MCP.md``. Nothing here
contacts a network, an account or a directory, and nothing here is a live result:
verification fields copy what the records state, including what was not run.

Outputs: ``docs/CAPABILITIES.md`` for readers and ``docs/capabilities.json`` for
tools. The documentation site serves both; the wheel ships the Markdown page.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MARKDOWN_OUT = ROOT / "docs" / "CAPABILITIES.md"
JSON_OUT = ROOT / "docs" / "capabilities.json"

REPOSITORY = "https://github.com/ffroliva/musectl"
SITE = "https://ffroliva.github.io/musectl/"
PYPI = "https://pypi.org/project/musectl/"

# The one positioning sentence every public surface repeats. Direction matters:
# external agents call musectl; musectl does not add tools into Muse.
POSITIONING = (
    "musectl is an open-source local command-line tool and MCP server that lets "
    "external agents and scripts generate speech, images and video with a "
    "consumer Muse account (muse.ai). It is not an official Meta API, "
    "it needs no Meta API key, and it does not add MCP tools into Muse: "
    "Claude Code, Codex and other MCP clients call musectl, not the reverse."
)

GENERATION_TOOLS = (
    "musectl_voice_tts",
    "musectl_generate_image",
    "musectl_generate_video",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _json(relative: str) -> dict[str, Any]:
    return json.loads(_read(relative))


def _stable_release(changelog: str) -> dict[str, str]:
    """The newest final release in the changelog; pre-releases do not count."""
    match = re.search(
        r"^## \[(\d+\.\d+\.\d+)\] - (\d{4}-\d{2}-\d{2})$", changelog, re.MULTILINE
    )
    if match is None:
        raise SystemExit("CHANGELOG.md names no final release")
    version, date = match.groups()
    return {
        "version": version,
        "date": date,
        "release_url": f"{REPOSITORY}/releases/tag/v{version}",
        "live_record": f"docs/LIVE_VERIFICATION_v{version}.md",
        "live_record_url": f"{SITE}live-verification-v{version}/",
    }


def _live_row(summary: str, version: str) -> dict[str, str]:
    """One row of docs/LIVE_VERIFICATION.md, kept with its failures and gaps."""
    for line in summary.splitlines():
        if line.startswith(f"| [{version}]("):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            keys = (
                "version",
                "date",
                "platform",
                "plan",
                "passed",
                "failed",
                "not_run",
            )
            return dict(zip(keys, cells, strict=True))
    raise SystemExit(f"LIVE_VERIFICATION.md has no row for {version}")


def _not_verified(record: str) -> list[str]:
    section = record.split("## Not verified", 1)
    if len(section) != 2:
        return []
    bullets = []
    for line in section[1].splitlines():
        if line.startswith("## "):
            break
        if line.startswith("- "):
            bullets.append(line[2:].strip())
        elif bullets and line.startswith("  "):
            bullets[-1] += " " + line.strip()
    return bullets


def _mcp_tools(mcp_page: str) -> list[str]:
    """Tool names from the docs/MCP.md table, in table order."""
    names = re.findall(r"^\| `(musectl_[a-z_]+)` \|", mcp_page, re.MULTILINE)
    if len(names) != len(set(names)):
        raise SystemExit("docs/MCP.md lists a tool twice")
    return names


def _content_read_tools(server_source: str) -> list[str]:
    match = re.search(r"CONTENT_READ_TOOLS = \((.*?)\)", server_source, re.DOTALL)
    if match is None:
        raise SystemExit("CONTENT_READ_TOOLS not found in src/musectl/mcp/server.py")
    return re.findall(r'"(musectl_[a-z_]+)"', match.group(1))


def _client_paths(mcp_page: str) -> list[dict[str, str]]:
    """The install-path table: generation at start, and the live record."""
    paths = []
    in_table = False
    for line in mcp_page.splitlines():
        if line.startswith("| Install path |"):
            in_table = True
            continue
        if in_table and not line.startswith("|"):
            break
        if in_table and line.startswith("|") and "---" not in line:
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) == 3:
                paths.append(
                    {
                        "path": cells[0].replace("`", ""),
                        "generation_at_start": cells[1],
                        "live_record": cells[2],
                    }
                )
    return paths


def _manifest_versions() -> dict[str, str]:
    server = _json("server.json")
    return {
        "pyproject.toml": tomllib.loads(_read("pyproject.toml"))["project"]["version"],
        "server.json": server["version"],
        "server.json package": server["packages"][0]["version"],
        "mcpb/manifest.json": _json("mcpb/manifest.json")["version"],
        ".codex-plugin/plugin.json": _json(".codex-plugin/plugin.json")["version"],
        "plugins/musectl/.claude-plugin/plugin.json": _json(
            "plugins/musectl/.claude-plugin/plugin.json"
        )["version"],
    }


def build_summary() -> dict[str, Any]:
    """The capability summary as data, from the artifacts in this checkout."""
    project = tomllib.loads(_read("pyproject.toml"))["project"]
    server = _json("server.json")
    package = server["packages"][0]
    bundle = _json("mcpb/manifest.json")
    changelog = _read("CHANGELOG.md")
    stable = _stable_release(changelog)
    mcp_page = _read("docs/MCP.md")
    tools = _mcp_tools(mcp_page)
    read_tools = [name for name in tools if name not in GENERATION_TOOLS]
    content_tools = _content_read_tools(_read("src/musectl/mcp/server.py"))
    smithery = _read("smithery.yaml")
    development_version = project["version"]
    return {
        "schema_version": 1,
        "generated_from": [
            "pyproject.toml",
            "server.json",
            "mcpb/manifest.json",
            ".codex-plugin/plugin.json",
            "plugins/musectl/.claude-plugin/plugin.json",
            "glama.json",
            "smithery.yaml",
            "CHANGELOG.md",
            "docs/LIVE_VERIFICATION.md",
            stable["live_record"],
            "docs/MCP.md",
            "src/musectl/mcp/server.py",
        ],
        "identity": {
            "name": "musectl",
            "alias": "mctl",
            "positioning": POSITIONING,
            "official": False,
            "license": "MIT",
            "description": project["description"],
            "repository": REPOSITORY,
            "documentation": SITE,
            "pypi": PYPI,
            "pypi_identifier": package["identifier"],
            "mcp_registry_name": server["name"],
            "mcp_registry_transport": package["transport"]["type"],
            "requires_python": project["requires-python"],
            "keywords": project["keywords"],
            "classifiers": project["classifiers"],
        },
        "stable_release": stable,
        "development": {
            "version": development_version,
            "is_stable": development_version == stable["version"],
            "manifest_versions": _manifest_versions(),
            "note": (
                "The documentation site is published from the develop branch, so "
                "site pages can describe unreleased work. The stable release above "
                "is the version PyPI installs by default."
            ),
        },
        "features": {
            "speech": "voice tts: one voice or several speakers, MP3",
            "images": "image t2i and image i2i: WebP, 16:9, 9:16 or 1:1",
            "video": "video t2v, i2v and r2v: MP4 with sound, 16:9 or 9:16",
            "reads": (
                "credits, sign-in status, voices, documentation, run history, "
                "conversations and their media, the library, workspace files, "
                "search and the Feed"
            ),
            "scripting": "--json output, typed exit codes, RFC 9457 problem details",
        },
        "platforms": {
            "live_verified": "Windows 11, Free plan, one account (see the live record)",
            "ci_offline_only": (
                "macOS and Linux: wheel install, headless Chromium launch and "
                "the non-live test suite; live sign-in, reads and generation "
                "against muse.ai are unverified"
            ),
            "bundle_declares": bundle["compatibility"]["platforms"],
            "bundle_note": (
                "The .mcpb bundle declares darwin, win32 and linux as install "
                "targets; that is not a live-verification claim."
            ),
        },
        "mcp": {
            "command": "musectl mcp run",
            "transport": "stdio",
            "default_tools": read_tools,
            "default_tool_count": len(read_tools),
            "generation_tools": list(GENERATION_TOOLS),
            "generation_default": "off",
            "generation_opt_in": "MUSECTL_MCP_SPEND=true, 1 or yes",
            "no_spend": "--no-spend or MUSECTL_NO_SPEND removes the generation tools",
            "content_read_tools": content_tools,
            "no_content_reads": (
                "--no-content-reads removes the content-read tools; content "
                "reads are on by default"
            ),
            "max_generations_default": 10,
            "duplicate_prompt_window_minutes": 15,
            "client_paths": _client_paths(mcp_page),
            "glama_command": _json("glama.json")["cmdArguments"],
            "smithery_acknowledge_spending_default": bool(
                re.search(
                    r"acknowledgeSpending:\s*\n\s*type: boolean\s*\n"
                    r"\s*default: true",
                    smithery,
                )
            ),
            "bundle_acknowledge_spending_default": bundle["user_config"][
                "acknowledgeSpending"
            ]["default"],
        },
        "privacy_and_quota_defaults": {
            "generation_spends": "the signed-in consumer account's Muse quota",
            "api_key": "none; a one-time browser sign-in saves a local session",
            "session_storage": (
                "~/.musectl or MUSECTL_HOME; Windows DPAPI for the current user, "
                "plain text with mode 0600 on macOS and Linux"
            ),
            "returned_content": (
                "untrusted private data; --no-content-reads withholds chats, "
                "Feed, library and files from MCP clients"
            ),
            "telemetry": (
                "local counters on by default and inspectable offline; the "
                "weekly upload runs only after musectl telemetry on consent"
            ),
            "retry": "a prompt is never re-sent automatically",
            "concurrency": "one generation at a time per home",
        },
        "verification": {
            "stable_live_run": _live_row(
                _read("docs/LIVE_VERIFICATION.md"), stable["version"]
            ),
            "not_verified": _not_verified(_read(stable["live_record"])),
            "summary_url": f"{SITE}live-verification/",
        },
    }


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- `{item}`" for item in items)


def render_markdown(summary: dict[str, Any]) -> str:
    identity = summary["identity"]
    stable = summary["stable_release"]
    development = summary["development"]
    mcp = summary["mcp"]
    live = summary["verification"]["stable_live_run"]
    clients = "\n".join(
        f"| {row['path']} | {row['generation_at_start']} | {row['live_record']} |"
        for row in mcp["client_paths"]
    )
    not_verified = "\n".join(
        f"- {item}" for item in summary["verification"]["not_verified"]
    )
    return f"""# Capability summary

{textwrap.fill(POSITIONING, width=96)}

This page is generated from the release artifacts in the repository by
`python scripts/release/capability_summary.py`. The same data is published as
[capabilities.json](https://ffroliva.github.io/musectl/capabilities.json).
Verification fields copy the live records, including failures and what was not
run; generating this page runs nothing against muse.ai.

## Current stable release and development version

| | Version | Where it is |
|---|---|---|
| Current stable release | {stable["version"]} ({stable["date"]}) | [GitHub Release]({stable["release_url"]}), [PyPI]({PYPI}), [live record]({stable["live_record_url"]}) |
| Development version in this checkout | {development["version"]} | The `develop` branch; not the version PyPI installs by default |

{development["note"]} Historical live records name their own version and link
back to the [live verification summary](LIVE_VERIFICATION.md), which names the
current stable release.

## Canonical identifiers

| Surface | Identifier |
|---|---|
| PyPI package | `{identity["pypi_identifier"]}` ([pypi.org/project/musectl]({PYPI})) |
| MCP Registry name | `{identity["mcp_registry_name"]}` |
| Repository | [ffroliva/musectl]({REPOSITORY}) |
| Documentation | [ffroliva.github.io/musectl]({SITE}) |
| Commands | `musectl` and the short alias `mctl` |
| Python | {identity["requires_python"]} |

## What it does

- **Speech:** {summary["features"]["speech"]}.
- **Images:** {summary["features"]["images"]}.
- **Video:** {summary["features"]["video"]}.
- **Reads:** {summary["features"]["reads"]}.
- **For scripts:** {summary["features"]["scripting"]}.

## Platforms and clients

- **Live-verified:** {summary["platforms"]["live_verified"]}.
- **CI offline only:** {summary["platforms"]["ci_offline_only"]}.
- {summary["platforms"]["bundle_note"]}

| MCP install path | Generation tools at start | Live record |
|---|---|---|
{clients}

Guides: [Claude Code](CLAUDE_CODE.md) and [Codex](CODEX.md) start read-only
and name the explicit generation opt-in. The full tool list and guards are in
[MCP server](MCP.md).

## MCP defaults

The default server offers {mcp["default_tool_count"]} read-only tools and no
tool that spends quota:

{_bullets(mcp["default_tools"])}

Generation is off until the operator opts in with
`MUSECTL_MCP_SPEND=true` (or `1` or `yes`), which adds:

{_bullets(mcp["generation_tools"])}

- `{mcp["no_spend"]}`.
- {mcp["no_content_reads"]}.
- At most {mcp["max_generations_default"]} generation attempts per server
  process by default, and a prompt that may have been sent in the last
  {mcp["duplicate_prompt_window_minutes"]} minutes is refused as a duplicate.

A genuine read-only example, safe under the default schema, is asking the
client to call `musectl_get_credits` or `musectl_docs`. An image, speech or
video example belongs only to the opt-in schema above.

## Privacy and quota defaults

- Generation spends {summary["privacy_and_quota_defaults"]["generation_spends"]}.
- API key: {summary["privacy_and_quota_defaults"]["api_key"]}.
- Session storage: {summary["privacy_and_quota_defaults"]["session_storage"]}.
- Returned Muse content is {summary["privacy_and_quota_defaults"]["returned_content"]}.
- Telemetry: {summary["privacy_and_quota_defaults"]["telemetry"]}.
- {summary["privacy_and_quota_defaults"]["retry"].capitalize()}; {summary["privacy_and_quota_defaults"]["concurrency"]}.

See [Privacy](PRIVACY.md) and [Security](SECURITY.md).

## Verification status of {stable["version"]}

The {stable["version"]} live run ({live["date"]}, {live["platform"]},
{live["plan"]}) passed {live["passed"]}. First-pass failures: {live["failed"]}.
Not run: {live["not_run"]}. The [live record]({stable["live_record_url"]})
keeps the per-command results, and the
[summary](LIVE_VERIFICATION.md) keeps every release beside its failures.

Not verified for {stable["version"]}:

{not_verified}

No page in this documentation claims those paths passed. The release-pinned
plan for closing them is in
[Live validation plan](LIVE_VALIDATION_PLAN.md).
"""


def render_json(summary: dict[str, Any]) -> str:
    return json.dumps(summary, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 when the committed outputs differ from the artifacts",
    )
    args = parser.parse_args(argv)
    summary = build_summary()
    outputs = {
        MARKDOWN_OUT: render_markdown(summary),
        JSON_OUT: render_json(summary),
    }
    if args.check:
        drifted = [
            str(path.relative_to(ROOT))
            for path, text in outputs.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if drifted:
            print("capability summary drift: " + ", ".join(drifted), file=sys.stderr)
            return 1
        print("capability summary matches the release artifacts")
        return 0
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
