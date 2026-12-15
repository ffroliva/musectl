import os
from pathlib import Path

import pytest

from musectl.adapters import output as output_module
from musectl.adapters.output import FolderOutput
from musectl.application.ports import FileConflict
from musectl.domain.problem import MuseProblem

ID = "workspace/imagine_media/abc.png"
CAPTURE_FAILED = "#capture-failed"


def symlink_or_skip(link: Path, target: Path, *, directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError:
        pytest.skip("this account cannot create symbolic links")


def written(path: Path | None) -> Path:
    assert path is not None
    return path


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
        "a\ud800b.png",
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
    path = written(out.write_named(name, b"data"))
    assert path.parent == tmp_path
    assert path.read_bytes() == b"data"
    assert name.split("-")[0].split(".")[0].upper() not in {"CON", "LPT1"}


def test_lone_surrogate_in_the_id_gives_a_usable_name(tmp_path: Path) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    first = out.name_for("a.png", "x\udc00", "png")
    assert first != out.name_for("a.png", "x\udc01", "png")
    assert written(out.write_named(first, b"d")).read_bytes() == b"d"


def test_empty_title_becomes_item_and_bad_ext_becomes_bin(tmp_path: Path) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.name_for("", ID, "../x").startswith("item-")
    assert out.name_for("", ID, "../x").endswith(".bin")


def test_unknown_desktop_extensions_become_bin_but_known_types_remain(
    tmp_path: Path,
) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    for ext in ("msc", "terminal"):
        assert out.name_for(f"invoice.{ext}", ID, ext).endswith(".bin")
    for ext in ("webp", "mp4", "mp3", "md"):
        assert out.name_for(f"notes.{ext}", ID, ext).endswith(f".{ext}")


def test_leading_dash_stem_is_prefixed(tmp_path: Path) -> None:
    assert (
        FolderOutput(tmp_path, overwrite=False)
        .name_for("-rf.png", ID, "png")
        .startswith("_")
    )


def test_overlong_folder_is_reported_as_invalid_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda _path: (_ for _ in ()).throw(OSError(36, "name too long")),
    )
    with pytest.raises(MuseProblem):
        FolderOutput(tmp_path / ("a" * 300), overwrite=False).check()


def test_folder_extension_pattern_is_shared_with_domain() -> None:
    from musectl.domain.media_filter import EXTENSION

    assert output_module.EXTENSION is EXTENSION


@pytest.mark.parametrize(
    ("ext", "kept"),
    [
        ("url", "bin"),
        ("exe", "bin"),
        ("lnk", "bin"),
        ("", "bin"),
        ("toolongext", "bin"),
        ("PNG", "png"),
        ("xlsx", "bin"),
        ("json", "json"),
    ],
)
def test_only_harmless_extensions_are_kept(tmp_path: Path, ext: str, kept: str) -> None:
    name = FolderOutput(tmp_path, overwrite=False).name_for("notes", ID, ext)
    assert name.endswith(f".{kept}")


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


def test_check_name_skips_same_size_and_refuses_a_known_different_size(
    tmp_path: Path,
) -> None:
    (tmp_path / "a.png").write_bytes(b"abcd")
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.check_name("b.png", 3) is False
    assert out.check_name("a.png", 4) is True
    assert out.check_name("a.png", None) is True
    with pytest.raises(FileConflict) as exc:
        out.check_name("a.png", 3)
    assert "--overwrite" in exc.value.problem.detail
    overwrite = FolderOutput(tmp_path, overwrite=True)
    assert overwrite.check_name("a.png", 3) is False
    assert overwrite.check_name("a.png", 4) is False
    assert overwrite.check_name("a.png", None) is False


def test_identical_bytes_are_skipped_without_overwrite(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(b"abc")
    assert FolderOutput(tmp_path, overwrite=False).write_named("a.png", b"abc") is None


def test_same_size_different_content_refused_without_overwrite(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(b"abc")
    output = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(FileConflict) as exc:
        output.write_named("a.png", b"xyz")
    assert "--overwrite" in exc.value.problem.detail
    assert (tmp_path / "a.png").read_bytes() == b"abc"


def test_overwrite_replaces_same_size_different_content(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(b"abc")
    out = FolderOutput(tmp_path, overwrite=True)
    out.check_name("a.png", 3)
    assert written(out.write_named("a.png", b"xyz")).read_bytes() == b"xyz"


def test_a_folder_in_the_way_is_refused(tmp_path: Path) -> None:
    (tmp_path / "a.png").mkdir()
    out = FolderOutput(tmp_path, overwrite=True)
    with pytest.raises(MuseProblem):
        out.check_name("a.png", 3)
    with pytest.raises(MuseProblem):
        out.write_named("a.png", b"abc")


def test_target_created_meanwhile_is_not_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_link = os.link

    def racing_link(src: object, dst: object) -> None:
        Path(str(dst)).write_bytes(b"theirs")
        real_link(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(output_module.os, "link", racing_link)
    output = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(MuseProblem) as exc:
        output.write_named("a.png", b"mine")
    assert exc.value.problem.exit_code == 2
    assert (tmp_path / "a.png").read_bytes() == b"theirs"
    assert [p.name for p in tmp_path.iterdir()] == ["a.png"]


def test_without_hard_links_the_file_is_still_written_exclusively(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_link(_src: object, _dst: object) -> None:
        raise OSError("hard links are not supported here")

    monkeypatch.setattr(output_module.os, "link", no_link)
    out = FolderOutput(tmp_path, overwrite=False)
    assert written(out.write_named("a.png", b"mine")).read_bytes() == b"mine"
    assert [p.name for p in tmp_path.iterdir()] == ["a.png"]


def test_unreadable_existing_file_is_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.png").write_bytes(b"abc")

    def unreadable(_self: Path) -> bytes:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_bytes", unreadable)
    output = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(MuseProblem) as exc:
        output.write_named("a.png", b"xyz")
    assert exc.value.problem.type.endswith(CAPTURE_FAILED)


def test_unstattable_existing_file_is_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.png").write_bytes(b"abc")
    real_stat = Path.stat

    def broken_stat(self: Path, **kwargs: object) -> os.stat_result:
        if self.name == "a.png" and not kwargs:
            raise PermissionError("denied")
        return real_stat(self, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "stat", broken_stat)
    output = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(MuseProblem):
        output.check_name("a.png", 3)


def test_failed_write_leaves_no_part_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_src: object, _dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output_module.os, "replace", broken)
    out = FolderOutput(tmp_path, overwrite=True)
    with pytest.raises(MuseProblem) as exc:
        out.write_named("a.png", b"abc")
    assert exc.value.problem.type.endswith(CAPTURE_FAILED)
    assert list(tmp_path.iterdir()) == []


def test_interrupted_write_leaves_no_part_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(_src: object, _dst: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(output_module.os, "replace", interrupted)
    output = FolderOutput(tmp_path, overwrite=True)
    with pytest.raises(KeyboardInterrupt):
        output.write_named("a.png", b"abc")
    assert list(tmp_path.iterdir()) == []


def test_another_writers_part_file_is_left_alone(tmp_path: Path) -> None:
    (tmp_path / "a.png.part").write_bytes(b"theirs")
    (tmp_path / "a.png.part.d").mkdir()
    FolderOutput(tmp_path, overwrite=False).write_named("a.png", b"new")
    assert (tmp_path / "a.png.part").read_bytes() == b"theirs"
    assert (tmp_path / "a.png").read_bytes() == b"new"
    assert len(list(tmp_path.iterdir())) == 3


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
        out.check_name("a.png", 4)
    with pytest.raises(MuseProblem):
        out.write_named("a.png", b"new")
    assert outside.read_bytes() == b"keep"


def test_symlinked_folder_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    symlink_or_skip(link, real, directory=True)
    output = FolderOutput(link, overwrite=False)
    with pytest.raises(MuseProblem):
        output.check()


def test_check_creates_the_folder_and_leaves_no_probe(tmp_path: Path) -> None:
    folder = tmp_path / "a" / "b"
    FolderOutput(folder, overwrite=False).check()
    assert folder.is_dir()
    assert os.listdir(folder) == []


def test_check_refuses_a_file(tmp_path: Path) -> None:
    blocker = tmp_path / "f"
    blocker.write_text("x")
    output = FolderOutput(blocker, overwrite=False)
    with pytest.raises(MuseProblem):
        output.check()


def test_without_hard_links_a_name_taken_meanwhile_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_link(_src: object, dst: object) -> None:
        Path(str(dst)).write_bytes(b"theirs")
        raise OSError("hard links are not supported here")

    monkeypatch.setattr(output_module.os, "link", no_link)
    output = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(MuseProblem):
        output.write_named("a.png", b"mine")
    assert (tmp_path / "a.png").read_bytes() == b"theirs"


@pytest.mark.parametrize(
    "title", ["NUL .a", "con .a", "COM\u00b9.a", "CONIN$", "lpt\u00b3", "aux.tar.gz"]
)
def test_reserved_windows_names_are_prefixed(tmp_path: Path, title: str) -> None:
    assert (
        FolderOutput(tmp_path, overwrite=False).name_for(title, ID, "a").startswith("_")
    )


def test_probe_is_as_long_as_the_longest_part_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probes: list[Path] = []
    monkeypatch.setattr(output_module, "_probe", probes.append)
    out = FolderOutput(tmp_path, overwrite=False)
    out.check()
    longest = out.name_for("x" * 300, ID, "abcdefgh") + ".12345678.part"
    assert len(probes[0].name) >= len(longest)


def test_identical_file_written_meanwhile_counts_as_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_link = os.link

    def racing_link(src: object, dst: object) -> None:
        Path(str(dst)).write_bytes(b"mine")
        real_link(src, dst)  # type: ignore[arg-type]

    monkeypatch.setattr(output_module.os, "link", racing_link)
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.write_named("a.png", b"mine") is None
    assert [p.name for p in tmp_path.iterdir()] == ["a.png"]


def test_without_hard_links_an_identical_file_meanwhile_counts_as_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_link(_src: object, dst: object) -> None:
        Path(str(dst)).write_bytes(b"mine")
        raise OSError("hard links are not supported here")

    monkeypatch.setattr(output_module.os, "link", no_link)
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.write_named("a.png", b"mine") is None


def test_junction_folder_is_refused(tmp_path: Path) -> None:
    winapi = pytest.importorskip("_winapi")
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "junction"
    winapi.CreateJunction(str(real), str(link))
    output = FolderOutput(link, overwrite=False)
    with pytest.raises(MuseProblem):
        output.check()


def test_a_name_that_was_taken_and_freed_again_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def taken_then_freed(_src: object, _dst: object) -> None:
        raise FileExistsError("taken")

    monkeypatch.setattr(output_module.os, "link", taken_then_freed)
    output = FolderOutput(tmp_path, overwrite=False)
    with pytest.raises(MuseProblem):
        output.write_named("a.png", b"mine")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "filename",
    [
        "report.html",
        "page.htm",
        "memo.doc",
        "note.rtf",
        "spec.docx",
        "draft.odt",
    ],
)
def test_active_document_extensions_save_as_bin(tmp_path: Path, filename: str) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    ext = filename.rsplit(".", 1)[-1]
    name = out.name_for(filename, ID, ext)
    assert name.endswith(".bin")
    path = written(out.write_named(name, b"data"))
    assert path.suffix == ".bin"


@pytest.mark.parametrize("ext", ["csv", "md", "txt", "json", "pdf"])
def test_plain_document_extensions_are_kept(tmp_path: Path, ext: str) -> None:
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.name_for(f"notes.{ext}", ID, ext).endswith(f".{ext}")


def test_mtime_helpers_are_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for symbol in ("_set_mtime", "_same_mtime", "_MTIME_TOLERANCE_NS", "_timestamp_ns"):
        assert not hasattr(output_module, symbol)
    utime_calls: list[object] = []
    monkeypatch.setattr(os, "utime", lambda *args, **kwargs: utime_calls.append(args))
    written(FolderOutput(tmp_path, overwrite=False).write_named("a.md", b"abcd"))
    assert utime_calls == []


def test_check_name_without_skip_by_size_always_downloads(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_bytes(b"abcd")
    out = FolderOutput(tmp_path, overwrite=False)
    assert out.check_name("a.md", 4, skip_by_size=False) is False
    assert out.check_name("a.md", 3, skip_by_size=False) is False
    assert out.check_name("a.md", None, skip_by_size=False) is False
    (tmp_path / "dir.md").mkdir()
    with pytest.raises(MuseProblem):
        out.check_name("dir.md", 3, skip_by_size=False)
