"""``uvx`` ignores the lock: the MCP SDK is capped to the minor version that is tested."""

from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_mcp_is_capped_to_the_locked_minor_version() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    spec = next(d for d in project["project"]["dependencies"] if d.startswith("mcp"))
    version = next(p["version"] for p in lock["package"] if p["name"] == "mcp")
    major, minor = (int(part) for part in version.split(".")[:2])
    assert spec == f"mcp>={major}.{minor},<{major}.{minor + 1}"
