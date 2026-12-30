"""What the container files promise, checked as text: no Docker is needed."""

from __future__ import annotations

import io
import json
import re
import runpy
import tarfile
import tomllib
from pathlib import Path

import pytest

from musectl.mcp.spend_tools import SPEND_TOOLS

ROOT = Path(__file__).resolve().parents[1]
# Never in an image, wherever they are under an allowed folder.
PRIVATE = (
    "**/session.json",
    "**/.auth",
    "**/.musectl*",
    "**/*.har",
    "**/.local",
    "**/.env*",
)


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _lines(name: str) -> list[str]:
    """Instructions or patterns: no comments, blank lines or line continuations."""
    text = re.sub(r"\\\n\s*", "", _read(name))
    return [s for line in text.splitlines() if (s := line.strip()) and s[0] != "#"]


def _readme_section(title: str) -> str:
    return _read("docker/README.md").split(f"\n## {title}\n")[1].split("\n## ")[0]


def _service(name: str) -> str:
    services = _read("docker/docker-compose.yml").split("\nservices:\n")[1]
    services = services.split("\nvolumes:\n")[0]
    return re.split(r"^  (?=\w+:$)", services, flags=re.MULTILINE)[
        ["login", "run", "mcp"].index(name) + 1
    ]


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


def _ends_unprivileged(lines: list[str]) -> bool:
    users = [line.split()[1] for line in lines if line.startswith("USER ")]
    return bool(users) and users[-1].split(":")[0] not in ("root", "0")


@pytest.mark.parametrize("user", ["root", "0", "root:root", "0:0", "root:musectl"])
def test_a_root_user_is_refused_with_or_without_a_group(user: str) -> None:
    assert not _ends_unprivileged(["USER musectl", f"USER {user}"])


def test_the_image_runs_unprivileged_with_generation_off() -> None:
    lines = _lines("docker/Dockerfile")
    assert _ends_unprivileged(lines)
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
        "ffmpeg",
        "playwright install --with-deps chromium",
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


def test_compose_builds_the_shared_image_once() -> None:
    compose = "\n".join(_lines("docker/docker-compose.yml"))
    assert compose.count("build:") == 1
    assert "build:" in _service("run")
    # The other two only use that image, and never look for it in a registry.
    for name in ("login", "mcp"):
        assert "pull_policy: never" in _service(name), name


def test_compose_passes_the_telemetry_opt_outs_through() -> None:
    shared = _read("docker/docker-compose.yml").split("\nservices:\n")[0]
    # No value: set only when the host sets it.
    for name in ("MUSECTL_TELEMETRY", "DO_NOT_TRACK"):
        assert re.search(rf"^    {name}:$", shared, re.MULTILINE), name
    assert "environment: &privacy\n" in shared
    for service in ("login", "run", "mcp"):
        block = _service(service)
        assert "<<: *musectl\n" in block, service
        # A service's own environment replaces the shared one unless it merges it.
        assert "environment:" not in block or "<<: *privacy\n" in block, service


def test_the_output_folder_comes_with_the_checkout() -> None:
    # Docker would otherwise create it as root, and user 1000 could not write.
    assert _lines("docker/output/.gitignore") == ["*", "!.gitignore"]
    before_the_client = _readme_section("MCP server").split("```json")[0]
    assert "user id 1000" in before_the_client
    assert "mkdir -p" in before_the_client


def test_the_readme_states_what_a_user_must_know() -> None:
    readme = " ".join(_read("docker/README.md").split())
    assert "first release that ships `docker/`" in readme
    assert "xhost +si:localuser:#1000" in readme
    assert "xhost -si:localuser:#1000" in readme
    assert "+local:" not in readme
    assert "`MUSECTL_OUTPUT`, which must be an absolute path" in readme
    assert "telemetry upload" in readme
    assert "Uploads from the container are not verified" in readme


def test_the_smoke_test_launches_both_chromium_builds() -> None:
    smoke = _read("docker/smoke.py")
    # None is the headless shell; "chromium" is the full build that `auth login` opens.
    assert 'for channel in (None, "chromium"):' in smoke
    assert "launch(channel=channel, headless=True)" in smoke


def _add(archive: tarfile.TarFile, name: str, content: bytes = b"") -> None:
    member = tarfile.TarInfo(name)
    member.size = len(content)
    archive.addfile(member, io.BytesIO(content))


def _saved_image(path: Path, *layers: tuple[str, ...]) -> str:
    """A ``docker save`` archive whose layers hold these member names."""
    blobs = [f"blobs/sha256/{number}" for number in range(len(layers))]
    with tarfile.open(path, "w") as image:
        for number, (blob, names) in enumerate(zip(blobs, layers, strict=True)):
            content = io.BytesIO()
            # The containerd store saves compressed layers, the classic one does not.
            with tarfile.open(fileobj=content, mode="w:gz" if number else "w") as layer:
                for name in names:
                    _add(layer, name)
            _add(image, blob, content.getvalue())
        _add(image, "manifest.json", json.dumps([{"Layers": blobs}]).encode())
    return str(path)


SCANNER = runpy.run_path(str(ROOT / "docker" / "scan_layers.py"))
CHECK_TOOLS = runpy.run_path(str(ROOT / "docker" / "smoke.py"))["check_tools"]


def test_the_layer_scan_looks_for_every_name_the_build_leaves_out() -> None:
    assert sorted(SCANNER["PRIVATE"]) == sorted(p.removeprefix("**/") for p in PRIVATE)


def test_the_smoke_test_accepts_a_new_tool_that_generates_nothing() -> None:
    CHECK_TOOLS(["musectl_docs", "musectl_a_read_tool_added_later"])


@pytest.mark.parametrize(
    "names", [[], *(["musectl_docs", t] for t in sorted(SPEND_TOOLS))]
)
def test_the_smoke_test_refuses_a_generation_tool_or_an_empty_server(
    names: list[str],
) -> None:
    with pytest.raises(SystemExit, match="smoke test failed"):
        CHECK_TOOLS(names)


@pytest.mark.parametrize(
    "name",
    [
        "opt/musectl/src/session.json",
        "app/.auth/state",
        "opt/venv/.musectl-old/history",
        "opt/musectl/docs/capture.har",
        "app/.local/notes",
        "data/history.db",
        "opt/musectl/src/.env",
        "app/.env.local",
        "./data/profile_default/state",
    ],
)
def test_the_layer_scan_finds_private_files(tmp_path: Path, name: str) -> None:
    image = _saved_image(tmp_path / "image.tar", ("etc/hosts",), (name,))
    assert [found.split(": ", 1)[1] for found in SCANNER["scan"](image)] == [name]


def test_the_layer_scan_finds_a_file_that_a_later_layer_deletes(
    tmp_path: Path,
) -> None:
    image = _saved_image(
        tmp_path / "image.tar", ("src/session.json",), ("src/.wh.session.json",)
    )
    with pytest.raises(SystemExit, match=r"src/session\.json"):
        SCANNER["main"]([image])


def test_the_layer_scan_passes_a_clean_image(tmp_path: Path) -> None:
    # Whole path parts only: none of these is one of the private names.
    names = ("data", "usr/share/locale", "opt/venv/session.json.py", "srv/data/x")
    SCANNER["main"]([_saved_image(tmp_path / "image.tar", names)])


def test_the_layer_scan_refuses_an_image_without_layers(tmp_path: Path) -> None:
    image = _saved_image(tmp_path / "image.tar")
    with pytest.raises(SystemExit, match="no layer"):
        SCANNER["main"]([image])


def test_the_image_workflow_plants_builds_smokes_and_scans() -> None:
    workflow = _read(".github/workflows/docker.yml")
    paths = re.findall(
        r"^      - (\S+)$", workflow.split("\npermissions:")[0], re.MULTILINE
    )
    assert paths == [
        "docker/**",
        ".dockerignore",
        "pyproject.toml",
        "uv.lock",
        "hatch_build.py",
        "src/**",
        "docs/**",
        "README.md",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        ".github/workflows/docker.yml",
    ]
    steps = [
        "echo planted",
        "docker-compose.yml build",
        "--network none",
        "docker/smoke.py",
        "docker save ",
        "docker/scan_layers.py",
    ]
    positions = [workflow.find(step) for step in steps]
    assert -1 not in positions, dict(zip(steps, positions, strict=True))
    assert positions == sorted(positions)
    # The allow-list takes src whole, so each private name is planted under it too.
    for planted in ("session.json", ".musectl", "x.har", ".auth", ".local", ".env"):
        assert re.search(rf"\ssrc/(\S+/)?{re.escape(planted)}[/\s]", workflow), planted
    assert "timeout-minutes: " in workflow
    actions = re.findall(r"uses: (\S+)", workflow)
    assert actions
    assert all(re.search(r"@[0-9a-f]{40}$", action) for action in actions), actions
    for publishing in ("docker push", "login-action", "push: true", "packages: write"):
        assert publishing not in workflow
