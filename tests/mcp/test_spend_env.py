"""``MUSECTL_MCP_SPEND``: how a client's spending tick-box reaches ``musectl mcp run``."""

from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest

from musectl.cli import Deps, build_parser
from musectl.mcp import server
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

ROOT = Path(__file__).resolve().parents[2]
_UNSET_LITERAL = "${user_config.acknowledgeSpending}"


def _no_spend(monkeypatch: pytest.MonkeyPatch, *options: str) -> bool:
    """The ``no_spend`` that ``mcp run`` builds its server with; nothing is served."""
    seen: list[server.McpSettings] = []

    async def serve(_server: object) -> None:
        return None

    monkeypatch.setattr(
        server, "build_server", lambda settings, _: seen.append(settings)
    )
    monkeypatch.setattr(server, "serve_stdio", serve)
    args = build_parser().parse_args(["mcp", "run", *options])
    deps = Deps(FakeGateway(), nullcontext, MemoryHistory())
    asyncio.run(args.handler(args, deps))
    return seen[0].no_spend


@pytest.mark.parametrize("value", ["true", "True", "TRUE", "1", "yes", "Yes"])
def test_an_accepted_value_keeps_the_generation_tools(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MCP_SPEND", value)
    assert _no_spend(monkeypatch) is False


@pytest.mark.parametrize(
    "value", ["", "false", "False", "0", "no", "on", " true", _UNSET_LITERAL]
)
def test_any_other_value_behaves_as_no_spend(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MCP_SPEND", value)
    assert _no_spend(monkeypatch) is True


def test_unset_changes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MUSECTL_MCP_SPEND", raising=False)
    assert _no_spend(monkeypatch) is False
    assert _no_spend(monkeypatch, "--no-spend") is True


def test_the_no_spend_option_wins_over_the_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MUSECTL_MCP_SPEND", "true")
    assert _no_spend(monkeypatch, "--no-spend") is True


def _json(path: str) -> dict[str, Any]:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("server_entry", "declaration", "declared_under"),
    [
        (
            ("plugins/musectl/.mcp.json", "mcpServers", "musectl"),
            "plugins/musectl/.claude-plugin/plugin.json",
            "userConfig",
        ),
        (
            ("mcpb/manifest.json", "server", "mcp_config"),
            "mcpb/manifest.json",
            "user_config",
        ),
    ],
)
def test_the_tick_box_is_declared_and_passed_to_the_server(
    server_entry: tuple[str, str, str], declaration: str, declared_under: str
) -> None:
    path, outer, inner = server_entry
    assert _json(path)[outer][inner]["env"] == {"MUSECTL_MCP_SPEND": _UNSET_LITERAL}
    box = _json(declaration)[declared_under]["acknowledgeSpending"]
    assert (box["type"], box["default"]) == ("boolean", False)
