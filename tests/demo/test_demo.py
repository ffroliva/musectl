"""The demo: a bundled sample in place of a generation."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from musectl import configurator, demo
from musectl.application.ports import Output
from musectl.domain.inspect import inspect, is_complete_mp3
from musectl.domain.problem import MuseProblem, capture_failed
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
    assert sample.command.startswith(f"musectl {kind} ")
    if kind == "voice":
        assert is_complete_mp3(data)
        assert done.info is None
    else:
        assert done.info is not None
        assert done.info == inspect(sample.kind, data)


def test_a_file_that_exists_is_kept(tmp_path: Path) -> None:
    target = tmp_path / "taken.mp3"
    target.write_bytes(b"mine")

    output = configurator.file_output(target, None, "demo", ".mp3")
    with pytest.raises(MuseProblem, match="taken"):
        demo.demo(demo.SAMPLES["voice"], output)

    assert target.read_bytes() == b"mine"


def test_a_failed_write_does_not_point_at_the_chat(tmp_path: Path) -> None:
    class FullDisk:
        def check(self) -> None: ...

        def write(self, data: bytes, extension: str) -> Path:
            raise capture_failed("could not write; the result is in the muse.ai chat")

        def suffix_mismatch(self, extension: str) -> bool:
            return False

    output = FullDisk()
    with pytest.raises(MuseProblem) as failure:
        demo.demo(demo.SAMPLES["voice"], output)

    assert failure.value.problem.exit_code == 2
    assert "chat" not in str(failure.value)


def test_the_source_distribution_holds_the_sample_clip_and_no_other() -> None:
    """The wheel is built from it. The entries are gitignore patterns."""
    root = SOURCE.parent
    build = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    excluded = build["tool"]["hatch"]["build"]["targets"]["sdist"]["exclude"]
    clip = f"/docs/assets/{demo.SAMPLES['video'].file}"

    assert [entry for entry in excluded if "assets" in entry] == [
        "/docs/assets/clips/*",
        f"!{clip}",
    ]
    for sample in demo.SAMPLES.values():
        assert (root / "docs" / "assets" / sample.file).is_file()
