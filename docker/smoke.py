"""Checks a built image from the inside. Nothing here contacts muse.ai.

docker run --rm -i --network none IMAGE python - < docker/smoke.py
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from contextlib import suppress
from pathlib import Path

from mcp import Client, StdioServerParameters
from playwright.sync_api import sync_playwright

from musectl.mcp.spend_tools import SPEND_TOOLS


def check(passed: bool, message: str) -> None:
    if not passed:
        raise SystemExit(f"smoke test failed: {message}")


def output(*command: str) -> str:
    done = subprocess.run(command, check=True, capture_output=True, text=True)  # noqa: S603
    return done.stdout.strip()


def sandbox_flags() -> str:
    """Launch both Chromium builds headless and report whether they run sandboxed."""
    off: list[bool] = []
    with sync_playwright() as playwright:
        # None is the headless shell; "chromium" is the full build for `auth login`.
        for channel in (None, "chromium"):
            browser = playwright.chromium.launch(channel=channel, headless=True)
            flags: set[bytes] = set()
            try:
                page = browser.new_page()
                page.set_content("<p>ok</p>")
                check(page.inner_text("p") == "ok", "Chromium rendered nothing")
                for command_line in Path("/proc").glob("[0-9]*/cmdline"):
                    with suppress(OSError):  # the process ended while it was listed
                        flags.update(command_line.read_bytes().split(b"\0"))
            finally:
                browser.close()
            off.append(b"--no-sandbox" in flags)
    return "off (--no-sandbox)" if all(off) else "on or unknown"


async def tool_names() -> list[str]:
    # The whole environment: the client's default drops MUSECTL_MCP_SPEND.
    server = StdioServerParameters(
        command="musectl",
        args=["mcp", "run", "--root", "/output"],
        env=dict(os.environ),
    )
    async with Client(server) as client:
        return [tool.name for tool in (await client.list_tools()).tools]


def check_tools(names: list[str]) -> None:
    check("musectl_docs" in names, "the MCP server offers no read tools")
    spending = sorted(SPEND_TOOLS.intersection(names))
    check(not spending, f"the MCP server offers generation tools: {spending}")


def main() -> None:
    check(os.getuid() != 0, "the image runs as root")
    for folder in (os.environ["MUSECTL_HOME"], "/output"):
        check(os.access(folder, os.W_OK), f"{folder} is not writable")
    print("user id:", os.getuid())
    print(output("musectl", "--version"))
    check(bool(output("musectl", "docs")), "the image holds no documentation")
    print(output("ffmpeg", "-version").splitlines()[0])
    sandbox = sandbox_flags()
    print("Chromium sandbox:", sandbox)
    check(sandbox.startswith("off"), "docker/README.md states that the sandbox is off")
    names = asyncio.run(tool_names())
    print("MCP tools:", len(names), ", ".join(sorted(names)))
    check_tools(names)


if __name__ == "__main__":
    main()
