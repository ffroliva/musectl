"""The release metadata and the release workflow's publishing guarantees."""

from __future__ import annotations

import json
import re
import runpy
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict[str, Any]:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _jobs(name: str) -> dict[str, str]:
    """Split a workflow into its top-level jobs, keyed by job id."""
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):\n", body, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _version() -> str:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return pyproject["project"]["version"]


def _json(name: str) -> dict[str, Any]:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def test_server_json_versions_match_the_project_version() -> None:
    version = _version()
    server = _json("server.json")
    assert server["version"] == version
    assert [package["version"] for package in server["packages"]] == [version]


def test_bundle_and_plugin_versions_match_the_project_version() -> None:
    version = _version()
    bundle = tomllib.loads(
        (ROOT / "mcpb" / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert bundle["project"]["version"] == version
    assert bundle["project"]["dependencies"] == [f"musectl=={version}"]
    for manifest in (
        "mcpb/manifest.json",
        "plugins/musectl/.claude-plugin/plugin.json",
        ".codex-plugin/plugin.json",
    ):
        assert _json(manifest)["version"] == version, manifest


def test_the_bundle_is_built_from_files_at_its_root(tmp_path: Path) -> None:
    # The same command as the release workflow; a directory entry breaks the unpacker.
    build = _jobs("release.yml")["build"]
    files = ["manifest.json", "pyproject.toml", "server.py"]
    command = "python3 -m zipfile -c ../mcpb-dist/musectl.mcpb " + " ".join(files)
    assert command in build
    assert "working-directory: mcpb" in build
    bundle = tmp_path / "musectl.mcpb"
    subprocess.run(
        [sys.executable, "-m", "zipfile", "-c", str(bundle), *files],
        cwd=ROOT / "mcpb",
        check=True,
    )
    with zipfile.ZipFile(bundle) as archive:
        assert archive.namelist() == files
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["manifest_version"] == "0.4"
    assert manifest["server"]["type"] == "uv"
    assert manifest["server"]["entry_point"] == "server.py"
    assert manifest["server"]["mcp_config"]["args"][:4] == [
        "run",
        "--directory",
        "${__dirname}",
        "server.py",
    ]


def test_the_bundle_reaches_the_release_but_never_pypi() -> None:
    jobs = _jobs("release.yml")
    assert "name: mcpb" not in jobs["publish"]
    assert "name: mcpb" in jobs["github-release"]
    assert "mcpb-dist/musectl.mcpb" in jobs["github-release"]


def test_the_bundle_entry_runs_mcp_run_with_its_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(sys, "argv", ["server.py", "--root", "out"])
    monkeypatch.setattr("musectl.cli.main", lambda: seen.append(sys.argv[1:]) or 0)
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(ROOT / "mcpb" / "server.py"), run_name="__main__")
    assert stopped.value.code == 0
    assert seen == [["mcp", "run", "--root", "out"]]


def test_the_bundle_entry_reaches_the_real_mcp_run_parser() -> None:
    shown = subprocess.run(
        [sys.executable, str(ROOT / "mcpb" / "server.py"), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert "usage: musectl mcp run" in shown.stdout
    assert "--no-spend" in shown.stdout


def test_user_facing_files_never_name_the_release_candidate() -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    exempt = ("CHANGELOG.md", "docs/LIVE_VERIFICATION_", "src/", "tests/", "uv.lock")
    named = [
        name
        for name in listed.split("\0")
        if name
        and not name.startswith(exempt)
        and b"0.2.0rc1" in (ROOT / name).read_bytes()
    ]
    assert named == []


def test_every_publishing_job_skips_a_private_repository() -> None:
    for name in ("release.yml", "mcp-registry.yml", "pages.yml", "scorecard.yml"):
        for job_id, job in _jobs(name).items():
            if re.search(r"(id-token|contents|pages): write", job):
                assert "!github.event.repository.private" in job, (name, job_id)


def test_the_job_holding_the_pypi_token_runs_no_repository_code() -> None:
    publish = _jobs("release.yml")["publish"]
    assert "id-token: write" in publish
    assert "actions/checkout" not in publish
    assert "run:" not in publish


def test_the_registry_workflow_is_called_by_its_local_path() -> None:
    registry = _jobs("release.yml")["mcp-registry"]
    pattern = r"^    uses: \./\.github/workflows/mcp-registry\.yml\b"
    assert re.search(pattern, registry, re.MULTILINE)


def test_the_bundle_is_attested_in_its_own_job_before_the_release() -> None:
    workflow = _workflow("release.yml")
    jobs = workflow["jobs"]
    assert "attest-mcpb" in jobs
    attest = jobs["attest-mcpb"]
    assert attest["needs"] == "build"
    assert "!github.event.repository.private" in attest["if"]
    assert attest["permissions"] == {
        "id-token": "write",
        "attestations": "write",
    }
    steps = attest["steps"]
    assert all("run" not in step for step in steps)
    assert all(
        not step.get("uses", "").startswith("actions/checkout") for step in steps
    )
    assert any(
        step.get("uses", "").startswith("actions/download-artifact@")
        and step.get("with", {}).get("name") == "mcpb"
        and step.get("with", {}).get("path") == "mcpb-dist"
        for step in steps
    )
    assert any(
        step.get("uses", "").startswith("actions/attest@")
        and step.get("with", {}).get("subject-path") == "mcpb-dist/musectl.mcpb"
        for step in steps
    )
    raw = _jobs("release.yml")["attest-mcpb"]
    uses_lines = re.findall(r"^\s+- uses: .+$", raw, flags=re.MULTILINE)
    assert len(uses_lines) == 2
    assert all(re.search(r"@[0-9a-f]{40} # v\d+", line) for line in uses_lines)
    assert "attest-mcpb" in jobs["github-release"]["needs"]


def test_the_sbom_reaches_the_release_but_never_pypi() -> None:
    jobs = _workflow("release.yml")["jobs"]
    build_steps = jobs["build"]["steps"]
    assert any(
        "uv export" in step.get("run", "")
        and "--frozen" in step.get("run", "")
        and "--no-dev" in step.get("run", "")
        and "--format cyclonedx1.5" in step.get("run", "")
        and "sbom-dist/musectl.cdx.json" in step.get("run", "")
        for step in build_steps
    )
    assert any(
        step.get("uses", "").startswith("actions/upload-artifact@")
        and step.get("with", {}).get("name") == "sbom"
        and step.get("with", {}).get("path") == "sbom-dist/musectl.cdx.json"
        and step.get("with", {}).get("if-no-files-found") == "error"
        for step in build_steps
    )
    assert "name: sbom" not in _jobs("release.yml")["publish"]
    release_steps = jobs["github-release"]["steps"]
    assert any(
        step.get("uses", "").startswith("actions/download-artifact@")
        and step.get("with", {}).get("name") == "sbom"
        and step.get("with", {}).get("path") == "sbom-dist"
        for step in release_steps
    )
    assert any(
        "gh release create" in step.get("run", "")
        and "sbom-dist/musectl.cdx.json" in step.get("run", "")
        for step in release_steps
    )


def test_scorecard_publishes_results_within_the_action_restrictions() -> None:
    workflow = _workflow("scorecard.yml")
    assert "env" not in workflow
    assert "defaults" not in workflow
    top_perms = workflow.get("permissions", {})
    assert all(value != "write" for value in top_perms.values())
    assert list(workflow["jobs"]) == ["scorecard"]
    job = workflow["jobs"]["scorecard"]
    assert "!github.event.repository.private" in job["if"]
    assert job["runs-on"] == "ubuntu-latest"
    assert "env" not in job
    assert "defaults" not in job
    assert "container" not in job
    assert "services" not in job
    assert job["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "security-events": "write",
    }
    approved = (
        "actions/checkout@",
        "actions/upload-artifact@",
        "github/codeql-action/upload-sarif@",
        "ossf/scorecard-action@",
        "step-security/harden-runner@",
    )
    steps = job["steps"]
    assert all("run" not in step for step in steps)
    assert all(step.get("uses", "").startswith(approved) for step in steps)
    scorecard_step = next(
        step
        for step in steps
        if step.get("uses", "").startswith("ossf/scorecard-action@")
    )
    assert scorecard_step["with"]["publish_results"] is True
