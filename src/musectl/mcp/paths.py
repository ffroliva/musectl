"""Path validation for MCP inputs and output destinations."""

from __future__ import annotations

from pathlib import Path

from musectl.domain.problem import invalid_input


def confine(root: Path, value: str, *, home: Path) -> Path:
    """Resolve a path (following links) and require it under root, outside home."""
    # Before any filesystem call: resolving a UNC or device path can contact another host.
    if len(value) >= 2 and value[0] in "\\/" and value[1] in "\\/":
        raise invalid_input("path must not be a UNC or device path")
    try:
        base = root.expanduser().resolve()
        candidate = Path(value).expanduser()
        resolved = (
            candidate if candidate.is_absolute() else base / candidate
        ).resolve()
        protected = home.expanduser().resolve()
        resolved.relative_to(base)
        try:
            resolved.relative_to(protected)
        except ValueError:
            return resolved
    except (OSError, RuntimeError, ValueError):
        pass
    raise invalid_input(
        "path must resolve under the MCP root and outside the musectl home"
    )
