"""Module: bring this copy of musectl up to date.

Other packages use only the names below; ``_`` files are private to the module.
An *installation* is the copy that is running, and *working* means that a new
process can start it.
"""

from musectl.updates._update import Updated
from musectl.updates._update import update as _update
from musectl.updates._uv import uv_installation


def update() -> Updated:
    """Upgrade the running copy and its Chromium."""
    return _update(uv_installation())


__all__ = ["Updated", "update"]
