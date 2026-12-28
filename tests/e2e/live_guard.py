"""Opt-in guard shared by live tests and its unit tests."""

from __future__ import annotations

import os


def live_skip_reason(command: str, enabled: str, stdin_isatty: bool) -> str | None:
    """Return why a live test must skip, without contacting muse.ai."""
    if enabled != "1":
        return "set MUSECTL_LIVE=1 to run live tests"
    reused = os.environ.get("MUSECTL_LIVE_REUSE_SESSION") == "1"
    if command == "auth login" and not stdin_isatty and not reused:
        return "auth login requires -s and an interactive terminal"
    return None


def live_enabled() -> str:
    return os.environ.get("MUSECTL_LIVE", "")
