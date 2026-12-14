"""``uvx`` ignores the lock: runtime dependencies are capped to the tested versions."""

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


def test_cryptography_is_capped_to_the_locked_major_version() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    spec = next(
        d for d in project["project"]["dependencies"] if d.startswith("cryptography")
    )
    version = next(p["version"] for p in lock["package"] if p["name"] == "cryptography")
    major = int(version.split(".")[0])
    assert spec == f"cryptography>={major},<{major + 1}"


def test_cryptography_is_imported_only_by_the_noise_adapter() -> None:
    package = ROOT / "src" / "musectl"
    importers = {
        path.relative_to(package).parts[:2]
        for path in package.rglob("*.py")
        if "cryptography" in path.read_text(encoding="utf-8")
    }
    assert importers <= {("adapters", "noise")}


def test_websockets_is_capped_to_the_locked_major_version() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    spec = next(
        d for d in project["project"]["dependencies"] if d.startswith("websockets")
    )
    version = next(p["version"] for p in lock["package"] if p["name"] == "websockets")
    major = int(version.split(".")[0])
    assert spec == f"websockets>={major},<{major + 1}"
