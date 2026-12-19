"""Fail when a layer of a saved image holds a session, a capture or a musectl home.

python3 docker/scan_layers.py IMAGE.tar   (the archive ``docker save`` writes)

Each layer is read by itself, so a file that a later layer deletes is found too.
"""

from __future__ import annotations

import json
import sys
import tarfile
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

# One whole part of a path, at any depth.
PRIVATE = ("session.json", ".auth", ".musectl*", "*.har", ".local", ".env*")


def is_private(name: str) -> bool:
    parts = PurePosixPath(name).parts
    # /data is the image's musectl home: the folder is there, and it must be empty.
    if len(parts) > 1 and parts[0] == "data":
        return True
    return any(fnmatchcase(part, pattern) for part in parts for pattern in PRIVATE)


def scan(archive: str) -> list[str]:
    """``layer: path`` for every private path in the archive's layers."""
    with tarfile.open(archive) as image:
        manifest = json.load(image.extractfile("manifest.json"))
        layers = [layer for entry in manifest for layer in entry["Layers"]]
        if not layers:
            raise SystemExit("no layer in the archive: nothing was checked")
        found = []
        for layer in layers:
            with tarfile.open(fileobj=image.extractfile(layer)) as files:
                found += [f"{layer}: {n}" for n in files.getnames() if is_private(n)]
    return found


def main(arguments: list[str]) -> None:
    found = scan(arguments[0])
    if found:
        raise SystemExit("private files in the image:\n" + "\n".join(found))
    print("no private file in any layer")


if __name__ == "__main__":
    main(sys.argv[1:])
