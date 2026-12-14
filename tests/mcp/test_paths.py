"""MCP filesystem paths resolve inside the configured output root."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from musectl.domain.problem import MuseProblem
from musectl.mcp.paths import confine


def test_confine_resolves_relative_paths(tmp_path: Path) -> None:
    root = tmp_path / "root"
    assert (
        confine(root, "nested/a.webp", home=tmp_path / "home") == root / "nested/a.webp"
    )


@pytest.mark.parametrize("value", ["../x.webp"])
def test_confine_refuses_outside_root(tmp_path: Path, value: str) -> None:
    with pytest.raises(MuseProblem) as caught:
        confine(tmp_path / "root", value, home=tmp_path / "home")
    assert caught.value.problem.type.endswith("#invalid-input")


def test_confine_refuses_absolute_outside_path(tmp_path: Path) -> None:
    with pytest.raises(MuseProblem):
        confine(
            tmp_path / "root", str(tmp_path / "external.webp"), home=tmp_path / "home"
        )


def test_confine_refuses_links_that_escape_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    link = root / "escape.webp"
    try:
        link.symlink_to(tmp_path / "outside.webp")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")
    with pytest.raises(MuseProblem):
        confine(root, "escape.webp", home=tmp_path / "home")


def test_confine_refuses_home_even_when_home_is_under_root(tmp_path: Path) -> None:
    root = tmp_path / "root"
    home = root / ".musectl"
    with pytest.raises(MuseProblem):
        confine(root, ".musectl/session.json", home=home)


@pytest.mark.skipif(os.name != "nt", reason="Windows junctions are platform-specific")
def test_confine_refuses_windows_junction_escape(tmp_path: Path) -> None:
    import _winapi

    root, target = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    target.mkdir()
    _winapi.CreateJunction(str(target), str(root / "junction"))  # type: ignore[attr-defined]
    with pytest.raises(MuseProblem):
        confine(root, "junction/file.webp", home=tmp_path / "home")


@pytest.mark.parametrize(
    "value",
    [
        "\\\\host\\share\\x.webp",
        "//host/share/x.webp",
        "\\\\?\\C:\\x",
        "\\/host/x",
        "/\\host\\x",
    ],
)
def test_confine_refuses_unc_and_device_paths_before_touching_the_filesystem(
    tmp_path: Path, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def touched(*_: object, **__: object) -> Path:
        raise AssertionError("the filesystem was consulted")

    monkeypatch.setattr(Path, "resolve", touched)
    with pytest.raises(MuseProblem) as caught:
        confine(tmp_path / "root", value, home=tmp_path / "home")
    assert caught.value.problem.type.endswith("#invalid-input")
