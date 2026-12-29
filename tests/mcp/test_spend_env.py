"""How a client's tick-boxes reach ``musectl mcp run``: one variable for each box."""

from __future__ import annotations

import asyncio
import json
import re
import tomllib
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest

from musectl.cli import Deps, build_parser, run
from musectl.mcp import server, setup
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory

ROOT = Path(__file__).resolve().parents[2]
_UNSET_LITERAL = "${user_config.acknowledgeSpending}"
_UNSET_READS = "${user_config.withholdContent}"


def _settings(monkeypatch: pytest.MonkeyPatch, *options: str) -> server.McpSettings:
    """What ``mcp run`` builds its server with; nothing is served."""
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
    return seen[0]


def _no_spend(monkeypatch: pytest.MonkeyPatch, *options: str) -> bool:
    return _settings(monkeypatch, *options).no_spend


@pytest.mark.parametrize(
    ("value", "withheld"),
    [
        *(
            (value, True)
            for value in ("true", "True", "1", "yes", "on", " true", _UNSET_READS)
        ),
        *((value, False) for value in ("", "false", "False", "0", "no", "off")),
    ],
)
def test_a_ticked_box_withholds_content_however_it_is_written(
    value: str, withheld: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MCP_NO_CONTENT_READS", value)
    assert _settings(monkeypatch).no_content_reads is withheld
    assert _settings(monkeypatch, "--no-content-reads").no_content_reads is True


def test_content_is_read_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MUSECTL_MCP_NO_CONTENT_READS", raising=False)
    assert _settings(monkeypatch).no_content_reads is False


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


def test_unset_disables_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MUSECTL_MCP_SPEND", raising=False)
    assert _no_spend(monkeypatch) is True
    assert _no_spend(monkeypatch, "--no-spend") is True


def test_the_no_spend_option_wins_over_the_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MUSECTL_MCP_SPEND", "true")
    assert _no_spend(monkeypatch, "--no-spend") is True


@pytest.mark.parametrize("value", ["true", "1", "Yes"])
def test_the_no_spend_setting_wins_over_the_tick_box(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MUSECTL_MCP_SPEND", "true")
    monkeypatch.setenv("MUSECTL_NO_SPEND", value)
    assert _no_spend(monkeypatch) is True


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
    assert _json(path)[outer][inner]["env"] == {
        "MUSECTL_MCP_SPEND": _UNSET_LITERAL,
        "MUSECTL_MCP_NO_CONTENT_READS": _UNSET_READS,
    }
    for name in ("acknowledgeSpending", "withholdContent"):
        box = _json(declaration)[declared_under][name]
        assert (box["type"], box["default"]) == ("boolean", False)


def _at(path: str, *keys: str) -> dict[str, Any]:
    node = _json(path)
    for key in keys:
        node = node[key]
    return node


def _registry_entry() -> dict[str, Any]:
    """What a client builds from server.json when the user sets nothing."""
    package = _json("server.json")["packages"][0]
    return {
        "args": [argument["value"] for argument in package["packageArguments"]],
        "env": {
            variable["name"]: variable["default"]
            for variable in package["environmentVariables"]
            if "default" in variable
        },
    }


def _codex_setup_entry(folder: Path) -> dict[str, Any]:
    path, _ = setup.apply("codex")
    assert path.parent == folder
    return tomllib.loads(path.read_text(encoding="utf-8"))["mcp_servers"]["musectl"]


def _smithery_entry(config: dict[str, Any]) -> dict[str, Any]:
    """smithery.yaml's ``commandFunction`` entry for ``config``, read without JavaScript.

    A line of the ``env`` block in a form not known here fails, so none slips past.
    """
    text = (ROOT / "smithery.yaml").read_text(encoding="utf-8")
    [args] = re.findall(r"args: (\[[^\]]*\])", text)
    [block] = re.findall(r"env: \{\n(.*?)\n +\}\n", text, re.DOTALL)
    env: dict[str, str] = {}
    for line in block.splitlines():
        line = line.strip().rstrip(",")
        if spread := re.fullmatch(
            r"\.\.\.\(config\.(\w+)( === true)? \? \{ (\w+): ('\w+'|config\.\w+) \} : \{\}\)",
            line,
        ):
            key, strict, name, value = spread.groups()
            given = config.get(key)
            if given is True if strict else bool(given):
                env[name] = str(config.get(value[7:])) if "." in value else value[1:-1]
        else:
            fixed = re.fullmatch(r"(\w+): '([^']*)'", line)
            assert fixed, f"unknown line in the env block of smithery.yaml: {line}"
            env[fixed[1]] = fixed[2]
    return {"args": json.loads(args.replace("'", '"')), "env": env}


_CLIENTS: dict[str, Callable[[Path], dict[str, Any]]] = {
    "claude-plugin": lambda _: _at(
        "plugins/musectl/.mcp.json", "mcpServers", "musectl"
    ),
    "codex-plugin": lambda _: _at(
        "plugins/musectl/codex.mcp.json", "mcpServers", "musectl"
    ),
    "mcpb": lambda _: _at("mcpb/manifest.json", "server", "mcp_config"),
    "server.json": lambda _: _registry_entry(),
    "smithery": lambda _: _smithery_entry({}),
    "glama": lambda _: {"args": _json("glama.json")["cmdArguments"]},
    "setup-claude-desktop": lambda _: setup.claude_desktop_entry(),
    "setup-codex": _codex_setup_entry,
}


@pytest.mark.parametrize("client", list(_CLIENTS))
def test_a_client_config_offers_generation_only_after_an_opt_in(
    client: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    entry = _CLIENTS[client](tmp_path)
    args = entry["args"]
    # The bundle runs its own entry point, which adds ``mcp run`` itself.
    start = args.index("server.py" if "server.py" in args else "run") + 1
    monkeypatch.delenv("MUSECTL_MCP_SPEND", raising=False)
    for name, value in entry.get("env", {}).items():
        monkeypatch.setenv(name, value)
    assert _no_spend(monkeypatch, *args[start:]) is True
    monkeypatch.setenv("MUSECTL_MCP_SPEND", "true")
    assert _no_spend(monkeypatch, *args[start:]) is False


def test_the_registry_listings_declare_the_variable() -> None:
    package = _json("server.json")["packages"][0]
    declared = {item["name"]: item for item in package["environmentVariables"]}
    for name in ("MUSECTL_MCP_SPEND", "MUSECTL_MCP_NO_CONTENT_READS"):
        assert declared[name]["isRequired"] is False
        assert "default" not in declared[name]
    smithery = (ROOT / "smithery.yaml").read_text(encoding="utf-8")
    assert "acknowledgeSpending:" in smithery
    assert (
        "config.acknowledgeSpending === true ? { MUSECTL_MCP_SPEND: 'true' } : {}"
        in smithery
    )


@pytest.mark.parametrize("ticked", [False, True])
def test_the_smithery_box_sets_the_variable(ticked: bool) -> None:
    env = _smithery_entry({"acknowledgeSpending": ticked})["env"]
    assert env == ({"MUSECTL_MCP_SPEND": "true"} if ticked else {})


@pytest.mark.parametrize("ticked", [None, False, True, "true", 1, "yes"])
def test_the_smithery_box_withholds_content_however_it_is_written(
    ticked: object,
) -> None:
    env = _smithery_entry({"withholdContent": ticked})["env"]
    assert env == ({"MUSECTL_MCP_NO_CONTENT_READS": "true"} if ticked else {})


def test_both_setup_messages_say_generation_is_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    for outcome in ("Added the musectl server", "left unchanged"):
        assert run(["mcp", "setup", "--target", "codex"], lambda: pytest.fail()) == 0
        message = " ".join(capsys.readouterr().out.split())
        assert outcome in message
        assert "Generation tools are off unless" in message
        assert "MUSECTL_MCP_SPEND" in message


def test_an_install_with_the_privacy_box_never_starts_a_musectl_that_ignores_it() -> (
    None
):
    plugin = _at("plugins/musectl/.mcp.json", "mcpServers", "musectl")
    for entry in (plugin, _smithery_entry({})):
        assert entry["args"][:3] == ["--from", "musectl>=0.6.0", "musectl"]


def test_the_plugin_skill_respects_the_privacy_box() -> None:
    skill = (ROOT / "plugins/musectl/skills/musectl/SKILL.md").read_text("utf-8")
    reading = " ".join(skill.split("## Reading", 1)[1].split("\n## ", 1)[0].split())
    assert "`withholdContent`" in reading
    assert "do not read it with the terminal commands" in reading
