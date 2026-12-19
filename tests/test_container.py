"""What the container files promise, checked as text: no Docker is needed."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Never in an image, wherever they are under an allowed folder.
PRIVATE = ("**/session.json", "**/.auth", "**/.musectl*", "**/*.har", "**/.local")


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _lines(name: str) -> list[str]:
    """Instructions or patterns: no comments, blank lines or line continuations."""
    text = re.sub(r"\\\n\s*", "", _read(name))
    return [s for line in text.splitlines() if (s := line.strip()) and s[0] != "#"]


def test_the_build_context_is_an_allow_list() -> None:
    patterns = _lines(".dockerignore")
    assert patterns[:1] == ["*"]
    allowed = {p[1:] for p in patterns if p.startswith("!")}
    project = tomllib.loads(_read("pyproject.toml"))["project"]
    assert allowed == {
        "src",
        "docs",
        "pyproject.toml",
        "uv.lock",
        "hatch_build.py",
        project["readme"],
        *project["license-files"],
    }
    # The last match wins, so the private names are excluded again after the list.
    last = max(i for i, p in enumerate(patterns) if p.startswith("!"))
    assert set(PRIVATE) <= set(patterns[last + 1 :])


def test_images_are_pinned_by_digest() -> None:
    sources = re.findall(r"^FROM (\S+)", _read("docker/Dockerfile"), re.MULTILINE)
    assert sources
    assert all(re.search(r"@sha256:[0-9a-f]{64}$", s) for s in sources), sources


def test_the_image_runs_unprivileged_with_generation_off() -> None:
    lines = _lines("docker/Dockerfile")
    users = [line.split()[1] for line in lines if line.startswith("USER ")]
    assert users[-1:] not in ([], ["root"], ["0"])
    environment = " ".join(line for line in lines if line.startswith("ENV "))
    assert "MUSECTL_MCP_SPEND=false" in environment
    assert "MUSECTL_HOME=/data" in environment
    text = "\n".join(lines)
    # A named volume copies the owner of the folder it mounts over.
    assert "-o musectl -g musectl -m 0700 /data" in text
    assert text.index("-m 0700 /data") < text.index("VOLUME ")


def test_a_source_change_does_not_reinstall_the_browser() -> None:
    text = "\n".join(_lines("docker/Dockerfile"))
    steps = [
        "PLAYWRIGHT_BROWSERS_PATH=",
        "COPY pyproject.toml uv.lock ",
        "uv sync --frozen --no-dev --no-install-project",
        "playwright install --with-deps chromium",
        "ffmpeg",
        "COPY src ",
        "uv sync --frozen --no-dev --no-editable",
    ]
    positions = [text.find(step) for step in steps]
    assert -1 not in positions, dict(zip(steps, positions, strict=True))
    assert positions == sorted(positions)


def test_compose_opens_nothing_to_the_host() -> None:
    compose = "\n".join(_lines("docker/docker-compose.yml"))
    # Service names are told apart by their indentation, which _lines drops.
    services = _read("docker/docker-compose.yml").split("\nservices:\n")[1]
    services = services.split("\nvolumes:\n")[0]
    assert re.findall(r"^  (\w+):$", services, re.MULTILINE) == ["login", "run", "mcp"]
    for key in ("ports:", "network_mode:", "cap_add:", "privileged:"):
        assert key not in compose
    # The MCP root must be outside the musectl home.
    assert '"mcp", "run", "--root", "/output"' in compose
