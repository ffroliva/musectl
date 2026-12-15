import os
from pathlib import Path

import pytest

from musectl.adapters import output as output_module
from musectl.adapters.output import FolderOutput
from musectl.domain.problem import MuseProblem

ID = "workspace/imagine_media/abc.png"


def symlink_or_skip(link: Path, target: Path, *, directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError:
        pytest.skip("this account cannot create symbolic links")


@pytest.mark.parametrize(
    "title",
    [
        "../x.png",
        "..\\..\\x.png",
        "a\\b.png",
        "a/b.png",
        "\x1b[31mred\x1b[0m.png",
        "CON",
        "con.txt",
        "LPT1",
        "x" * 300 + ".png",
        "é" * 200,
        'a<b>c:d"e|f?g*h.png',
        "...",
        "",
        None,
        " trailing. ",
    ],
)
def test_hostile_names_stay_in_the_folder(tmp_path: Path, title: str | None) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    out.check()
    name = out.name_for(title, ID, "png")
    assert len(name.encode("utf-8")) <= 120
    assert not any(c in name for c in '<>:"/\\|?*\x1b')
    assert not name.startswith(".")
    path = out.write_named(name, b"data")
    assert path.parent == tmp_path
    assert path.read_bytes() == b"data"
    assert name.split("-")[0].split(".")[0].upper() not in {"CON", "LPT1"}


def test_empty_title_becomes_item_and_bad_ext_becomes_bin(tmp_path: Path) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.name_for("", ID, "../x").startswith("item-")
    assert out.name_for("", ID, "../x").endswith(".bin")


def test_names_differ_for_different_ids(tmp_path: Path) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.name_for("a.png", "workspace/x/a.png", "png") != out.name_for(
        "a.png", "workspace/y/a.png", "png"
    )


@pytest.mark.parametrize("name", ["", ".", "..", "../x", "a/b", "a\\b"])
def test_write_named_refuses_a_name_that_is_not_one_segment(
    tmp_path: Path, name: str
) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(MuseProblem):
        out.write_named(name, b"x")


def test_existing_identical_file_is_skipped(tmp_path: Path) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    (tmp_path / "a.png").write_bytes(b"abc")
    assert out.existing_same("a.png", 3)
    assert not out.existing_same("b.png", 3)


def test_existing_different_file_refused_without_overwrite(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(b"abcd")
    out = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(MuseProblem) as exc:
        out.existing_same("a.png", 3)
    assert "--overwrite" in exc.value.problem.detail
    with pytest.raises(MuseProblem):
        out.write_named("a.png", b"xyz")
    assert (tmp_path / "a.png").read_bytes() == b"abcd"
    allowed = FolderOutput(tmp_path, overwrite=True)
    assert not allowed.existing_same("a.png", 3)
    assert allowed.write_named("a.png", b"xyz").read_bytes() == b"xyz"


def test_identical_bytes_need_no_overwrite(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(b"abc")
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.write_named("a.png", b"abc") == tmp_path / "a.png"


def test_a_folder_in_the_way_is_refused(tmp_path: Path) -> None:
    (tmp_path / "a.png").mkdir()
    out = FolderOutput(tmp_path, overwrite=True)
    with pytest.raises(MuseProblem):
        out.existing_same("a.png", 3)
    with pytest.raises(MuseProblem):
        out.write_named("a.png", b"abc")


def test_failed_write_leaves_no_part_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_src: object, _dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output_module.os, "replace", broken)
    out = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(MuseProblem) as exc:
        out.write_named("a.png", b"abc")
    assert exc.value.problem.type.endswith("#capture-failed")
    assert list(tmp_path.iterdir()) == []


def test_stale_part_symlink_is_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"keep")
    folder = tmp_path / "out"
    folder.mkdir()
    symlink_or_skip(folder / "a.png.part", outside)
    FolderOutput(folder, overwrite=False).write_named("a.png", b"new")
    assert outside.read_bytes() == b"keep"
    assert (folder / "a.png").read_bytes() == b"new"


def test_symlink_target_is_refused(tmp_path: Path) -> None:
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"keep")
    folder = tmp_path / "out"
    folder.mkdir()
    symlink_or_skip(folder / "a.png", outside)
    out = FolderOutput(folder, overwrite=True)
    with pytest.raises(MuseProblem):
        out.existing_same("a.png", 4)
    with pytest.raises(MuseProblem):
        out.write_named("a.png", b"new")
    assert outside.read_bytes() == b"keep"


def test_symlinked_folder_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    symlink_or_skip(link, real, directory=True)
    with pytest.raises(MuseProblem):
        FolderOutput(link, overwrite=False).check()


def test_check_creates_the_folder_and_leaves_no_probe(tmp_path: Path) -> None:
    folder = tmp_path / "a" / "b"
    FolderOutput(folder, overwrite=False).check()
    assert folder.is_dir()
    assert os.listdir(folder) == []


def test_check_refuses_a_file(tmp_path: Path) -> None:
    blocker = tmp_path / "f"
    blocker.write_text("x")
    with pytest.raises(MuseProblem):
        FolderOutput(blocker, overwrite=False).check()


def test_interrupted_write_leaves_no_part_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(_src: object, _dst: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(output_module.os, "replace", interrupted)
    with pytest.raises(KeyboardInterrupt):
        FolderOutput(tmp_path, overwrite=False).write_named("a.png", b"abc")
    assert list(tmp_path.iterdir()) == []
