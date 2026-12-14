"""The config file: default settings that a flag or an environment variable overrides."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from musectl.adapters.session_store import default_home
from musectl.domain.problem import MuseProblem, invalid_input
from musectl.domain.settings import SETTINGS, check


def config_path() -> Path:
    """``$MUSECTL_CONFIG``, or ``config.json`` in the musectl home."""
    return Path(os.environ.get("MUSECTL_CONFIG") or default_home() / "config.json")


def load() -> dict[str, str]:
    """The stored settings; empty if there is no file, a problem if it is unusable."""
    path = config_path()
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise invalid_input(f"the config file {path} cannot be read as JSON") from None
    if not isinstance(values, dict):
        raise invalid_input(f"the config file {path} must hold a JSON object")
    for key, value in values.items():
        try:
            check(key, value)
        except MuseProblem:
            raise invalid_input(
                f"the config file {path} holds an invalid setting {key!r}; "
                "run `musectl config list` for the allowed values"
            ) from None
    return values


def save(values: dict[str, str]) -> None:
    """Write the settings atomically, readable by this user only."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix="config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(values, stream, indent=2, sort_keys=True)
        os.chmod(temporary, 0o600)  # mkstemp's mode is reduced by the umask
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def effective(key: str) -> tuple[str, str]:
    """The value in force for ``key`` and where it comes from."""
    setting = SETTINGS[key]
    if value := os.environ.get(setting.env):
        return value, "environment"
    if value := load().get(key):
        return value, "config file"
    return setting.default, "default"


def resolve(key: str) -> str | None:
    """Environment variable, else config file; ``None`` if neither sets ``key``."""
    value, source = effective(key)
    return None if source == "default" else value
