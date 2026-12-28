"""The demo: a bundled sample in place of a generation."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from musectl import configurator, demo
from musectl.application.ports import Output
from musectl.domain.inspect import inspect, is_complete_mp3
from musectl.domain.problem import MuseProblem
from tests.imported_names import SOURCE


def _output(sample: demo.Sample, folder: Path) -> Output:
    return configurator.file_output(None, folder, "demo", sample.suffix)


@pytest.mark.parametrize("kind", demo.SAMPLES)
def test_each_kind_saves_a_complete_file_and_names_its_command(
    kind: str, tmp_path: Path
) -> None:
    sample = demo.SAMPLES[kind]
    done = demo.demo(sample, _output(sample, tmp_path))

    data = done.path.read_bytes()
    assert done.path.parent == tmp_path
    assert done.path.suffix == sample.suffix
    assert done.size == len(data)
    assert done.command.startswith(f"musectl {kind} ")
    if kind == "voice":
        assert is_complete_mp3(data)
        assert done.info is None
    else:
        assert done.info is not None
        assert done.info == inspect(sample.kind, data)


def test_a_file_that_exists_is_kept(tmp_path: Path) -> None:
    target = tmp_path / "taken.mp3"
    target.write_bytes(b"mine")

    with pytest.raises(MuseProblem, match="taken"):
        demo.demo(
            demo.SAMPLES["voice"],
            configurator.file_output(target, None, "demo", ".mp3"),
        )

    assert target.read_bytes() == b"mine"


def test_every_sample_is_in_the_source_distribution() -> None:
    """The wheel is built from it, and most clips are left out of it."""
    root = SOURCE.parent
    build = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    excluded = build["tool"]["hatch"]["build"]["targets"]["sdist"]["exclude"]
    for sample in demo.SAMPLES.values():
        path = f"/docs/assets/{sample.file}"
        assert (root / path[1:]).is_file()
        assert not any(path.startswith(entry) for entry in excluded), path
