"""The documentation site, built once per test run and shared by the xdist workers."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, sync_playwright

from musectl.adapters.lock import FileLock
from musectl.domain.problem import MuseProblem

ROOT = Path(__file__).resolve().parents[2]
WEBSITE = ROOT / "website"
# The analytics hosts never resolve, so no browser test depends on the network.
NO_ANALYTICS = "--host-resolver-rules=" + ", ".join(
    f"MAP {host} ~NOTFOUND"
    for host in ("static.cloudflareinsights.com", "cloudflareinsights.com")
)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=[NO_ANALYTICS])
        try:
            yield b
        finally:
            b.close()


@pytest.fixture(scope="session")
def built_site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The built site; tests read it and never write into it."""
    shared = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        shared = shared.parent  # the run's directory, above each worker's own
    out_dir = shared / "site"
    built = shared / "site.built"
    while True:
        try:
            with FileLock(shared / "site.lock"):
                if not built.exists():
                    subprocess.run(
                        [
                            "uvx",
                            "--with-requirements",
                            str(WEBSITE / "requirements.txt"),
                            "mkdocs",
                            "build",
                            "--strict",
                            "-f",
                            str(WEBSITE / "mkdocs.yml"),
                            "-d",
                            str(out_dir),
                        ],
                        cwd=ROOT,
                        check=True,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                    )
                    built.touch()
            return out_dir
        except MuseProblem:  # the lock is held: another worker is building
            time.sleep(0.2)
