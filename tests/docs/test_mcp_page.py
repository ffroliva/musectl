"""The MCP pages say which tools exist and how each install path starts."""

from __future__ import annotations

import asyncio
import re
from contextlib import nullcontext
from pathlib import Path

import pytest

from musectl.cli import Deps
from musectl.mcp.server import McpSettings, build_server
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

DOCS = Path(__file__).resolve().parents[2] / "docs"


def _page(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("name", "stale"),
    [
        ("USAGE.md", "serves the read-only commands as tools"),
        ("MCP.md", "None of the tools below generates media"),
        ("MCP.md", "the generation tools start on"),
    ],
)
def test_no_page_says_the_server_cannot_generate(name: str, stale: str) -> None:
    assert stale not in " ".join(_page(name).split())


@pytest.mark.parametrize(
    ("path", "start"),
    [
        ("`musectl mcp setup`", "Off"),
        ("Codex plugin", "Off"),
        ("Claude Code plugin", "Off until the box is ticked"),
        ("`.mcpb` bundle", "Off until the box is ticked"),
        ("`uvx musectl mcp run`", "Off"),
    ],
)
def test_each_install_path_states_its_start_and_is_not_verified(
    path: str, start: str
) -> None:
    rows = [
        line for line in _page("MCP.md").splitlines() if line.startswith(f"| {path} |")
    ]
    assert len(rows) == 1, path
    cells = [cell.strip() for cell in rows[0].strip("|").split("|")]
    assert cells[1] == start
    assert cells[2].startswith("Not verified")


def test_the_store_build_and_the_tick_box_are_marked_unverified() -> None:
    page = " ".join(_page("MCP.md").split())
    assert "Microsoft Store build of Claude Desktop is not verified" in page
    assert "tick-box has not been verified end to end" in page


def test_tools_table_lists_every_registered_tool(tmp_path: Path) -> None:
    server = build_server(
        McpSettings(tmp_path, False), Deps(FakeGateway(), nullcontext, MemoryHistory())
    )
    registered = {tool.name for tool in asyncio.run(server.list_tools())}
    table = _page("MCP.md").split("## Tools", 1)[1].split("\n## ", 1)[0]
    documented = set(re.findall(r"^\| `(musectl_\w+)`", table, re.MULTILINE | re.ASCII))
    assert documented == registered


@pytest.mark.parametrize(
    "name",
    ["llms.txt", "docs/llms.txt", "docs/SECURITY.md", "website/overrides/main.html"],
)
def test_every_page_that_offers_generation_tools_names_the_opt_in(name: str) -> None:
    text = (DOCS.parent / name).read_text(encoding="utf-8")
    assert "MUSECTL_MCP_SPEND" in text


def _flat(name: str) -> str:
    return " ".join(_page(name).split())


def test_fixed_argument_installs_cannot_turn_on_no_content_reads() -> None:
    page = _flat("MCP.md")
    assert "plugin, `.mcpb` and Smithery installs have fixed arguments" in page
    assert '"args": ["musectl", "mcp", "run", "--no-content-reads"]' in page


def test_the_codex_plugin_opt_in_is_marked_unverified() -> None:
    assert "`config.toml` opt-in is not verified for the Codex plugin" in _flat(
        "MCP.md"
    )


def test_no_opt_in_example_drops_the_root() -> None:
    section = _page("MCP.md").split("### Opt in to generation", 1)[1]
    [example] = re.findall(
        r"```json\n(.*?)```", section.split("\n### ", 1)[0], re.DOTALL
    )
    assert "MUSECTL_MCP_SPEND" in example
    assert '"args"' not in example or "--root" in example


def test_usage_links_to_returned_content() -> None:
    section = _page("USAGE.md").split("## `musectl mcp`", 1)[1].split("\n## ", 1)[0]
    assert "--no-content-reads" in section
    assert "(MCP.md#returned-content)" in section


def test_claude_code_mcp_add_is_documented_with_generation_off() -> None:
    page = _page("MCP.md")
    assert "### Claude Code: `claude mcp add`" in page
    section = page.split("### Claude Code: `claude mcp add`", 1)[1].split("\n### ", 1)[
        0
    ]
    assert "claude mcp add musectl -- uvx musectl mcp run" in section
    assert "MUSECTL_MCP_SPEND" in section
    assert "generation" in section.lower()
    assert "off" in section.lower()
    rows = [
        line for line in page.splitlines() if line.startswith("| `claude mcp add` |")
    ]
    assert len(rows) == 1
    cells = [cell.strip() for cell in rows[0].strip("|").split("|")]
    assert cells[1] == "Off"


def test_readme_has_glama_section_for_mcp_server() -> None:
    readme = (DOCS.parent / "README.md").read_text(encoding="utf-8")
    assert "### Glama" in readme
    section = readme.split("### Glama", 1)[1].split("\n## ", 1)[0]
    assert "https://glama.ai/mcp/servers/ffroliva/musectl" in section
    assert "https://glama.ai/mcp/inspector" in section
    lower = section.lower()
    assert "tools" in lower
    assert "quality score" in lower
