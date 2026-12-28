import os
from pathlib import Path
from typing import Any

import pytest

from musectl.adapters.output import FileOutput
from musectl.domain.problem import MuseProblem


def test_output_creates_parent_and_writes_without_overwrite(tmp_path: Path) -> None:
    output = FileOutput(None, tmp_path / "new" / "dir", "clip")
    output.check()
    path = output.write(b"one", "mp3")
    assert path.read_bytes() == b"one"
    collision = output.write(b"two", "mp3")
    assert collision != path
    assert collision.read_bytes() == b"two"


def test_out_file_uses_detected_suffix_and_preserves_existing_target(
    tmp_path: Path,
) -> None:
    source = tmp_path / "clip.webp"
    target = tmp_path / "clip.jpg"
    target.write_bytes(b"existing")
    output = FileOutput(source, None, "clip")
    path = output.write(b"new", "jpg")
    assert path.suffix == ".jpg"
    assert path != target
    assert target.read_bytes() == b"existing"
    assert path.read_bytes() == b"new"


def test_unwritable_collision_names_fall_back_to_an_available_short_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.adapters import output as output_module

    target = tmp_path / "clip.jpg"
    target.mkdir()
    output = FileOutput(target, None, "clip")
    real_create = output_module._create
    calls = 0

    def fail_twice(path: Path, data: bytes) -> Path:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise IsADirectoryError()
        if calls == 2:
            raise OSError(36, "File name too long")
        return real_create(path, data)

    monkeypatch.setattr(output_module, "_create", fail_twice)
    written = output.write(b"paid", "jpg")
    assert written.read_bytes() == b"paid"
    assert written.name.startswith("clip-")


def test_output_refuses_file_directory_and_existing_file(tmp_path: Path) -> None:
    parent_file = tmp_path / "file"
    parent_file.write_text("x", encoding="utf-8")
    output = FileOutput(None, parent_file, "clip")
    with pytest.raises(MuseProblem) as exc:
        output.check()
    assert exc.value.problem.type.endswith("#invalid-input")
    target = tmp_path / "target.mp3"
    target.write_text("x", encoding="utf-8")
    output = FileOutput(target, None, "clip")
    with pytest.raises(MuseProblem) as exc:
        output.check()
    assert exc.value.problem.type.endswith("#invalid-input")


def test_output_file_parent_is_created(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "clip.mp3"
    FileOutput(target, None, "clip").check()
    assert target.parent.is_dir()


def test_uncreatable_output_directory_is_invalid_input(tmp_path: Path) -> None:
    parent_file = tmp_path / "file"
    parent_file.write_text("x", encoding="utf-8")
    output = FileOutput(None, parent_file / "sub", "clip")
    with pytest.raises(MuseProblem) as exc:
        output.check()
    assert exc.value.problem.type.endswith("#invalid-input")


def test_write_failure_points_to_the_chat(tmp_path: Path) -> None:
    output = FileOutput(None, tmp_path / "gone", "clip")
    output.check()
    (tmp_path / "gone").rmdir()
    with pytest.raises(MuseProblem) as exc:
        output.write(b"one", "mp3")
    assert exc.value.problem.type.endswith("#capture-failed")
    assert "muse.ai chat" in exc.value.problem.detail


@pytest.mark.parametrize("name", ["clip.webp", "clip.WEBP", "clip"])
def test_required_suffix_is_accepted(name: str, tmp_path: Path) -> None:
    FileOutput(tmp_path / name, None, "clip", ".webp").check()


@pytest.mark.parametrize("name", ["clip.JPG", "clip.JPEG"])
def test_uppercase_jpeg_suffix_is_accepted(name: str, tmp_path: Path) -> None:
    FileOutput(tmp_path / name, None, "clip", ".jpg").check()


def test_jpeg_suffix_alias_is_accepted(tmp_path: Path) -> None:
    FileOutput(tmp_path / "clip.jpeg", None, "clip", ".jpg").check()


def test_another_suffix_is_refused_before_anything_is_created(tmp_path: Path) -> None:
    output = FileOutput(tmp_path / "new" / "clip.png", None, "clip", ".webp")
    with pytest.raises(MuseProblem) as exc:
        output.check()
    assert exc.value.problem.type.endswith("#invalid-input")
    assert ".webp" in exc.value.problem.detail
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("suffix", [".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mp3"])
def test_out_dir_with_media_suffix_is_refused_before_creation(
    suffix: str, tmp_path: Path
) -> None:
    directory = tmp_path / f"fox{suffix}"
    output = FileOutput(None, directory, "clip")
    with pytest.raises(MuseProblem) as exc:
        output.check()
    assert exc.value.problem.type.endswith("#invalid-input")
    assert not directory.exists()


def test_out_dir_named_dot_png_is_refused_before_creation(tmp_path: Path) -> None:
    directory = tmp_path / ".png"
    output = FileOutput(None, directory, "clip")
    with pytest.raises(MuseProblem):
        output.check()
    assert not directory.exists()


@pytest.mark.parametrize(
    "name",
    [
        "a" * 300 + ".webp",
        pytest.param(
            "a?.webp",
            marks=pytest.mark.skipif(os.name != "nt", reason="legal outside Windows"),
        ),
        pytest.param(
            "clip:x.webp",
            marks=pytest.mark.skipif(os.name != "nt", reason="legal outside Windows"),
        ),
    ],
    ids=["too-long", "question-mark", "colon"],
)
def test_a_name_that_cannot_be_created_is_refused(name: str, tmp_path: Path) -> None:
    output = FileOutput(tmp_path / name, None, "clip", ".webp")
    with pytest.raises(MuseProblem) as exc:
        output.check()
    assert exc.value.problem.type.endswith("#invalid-input")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("named", [True, False], ids=["out-file", "out-dir"])
def test_a_read_only_folder_is_refused(
    named: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError(13, "read-only")

    monkeypatch.setattr(Path, "open", refuse)
    output = FileOutput(
        tmp_path / "clip.mp3" if named else None,
        None if named else tmp_path,
        "clip",
    )
    with pytest.raises(MuseProblem) as exc:
        output.check()
    assert exc.value.problem.type.endswith("#invalid-input")


@pytest.mark.parametrize("named", [True, False], ids=["out-file", "out-dir"])
def test_check_leaves_nothing_behind(named: bool, tmp_path: Path) -> None:
    FileOutput(
        tmp_path / "clip.mp3" if named else None,
        None if named else tmp_path,
        "clip",
    ).check()
    assert list(tmp_path.iterdir()) == []


def test_check_does_not_ask_pathlib_about_the_directory(
    tmp_path: Path, monkeypatch
) -> None:
    # On Linux Path.exists raises on a name too long.
    def too_long(self: Path) -> bool:
        raise OSError(36, "File name too long")

    monkeypatch.setattr(Path, "exists", too_long)
    FileOutput(None, tmp_path, "clip").check()


def test_a_failed_write_leaves_no_half_file(tmp_path: Path, monkeypatch) -> None:
    real_open = Path.open

    class FullDisk:
        def __init__(self, stream) -> None:
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *_: object) -> None:
            self.stream.close()

        def write(self, data: bytes) -> None:
            self.stream.write(data[:2])
            raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "open", lambda p, *a: FullDisk(real_open(p, *a)))
    target = tmp_path / "clip.mp4"

    output = FileOutput(target, None, "clip")

    with pytest.raises(MuseProblem):
        output.write(b"clip", "mp4")

    assert not target.exists()


@pytest.mark.parametrize("extension", ["webp", "png", "jpg", "mp4", "mp3"])
def test_a_name_without_a_suffix_gets_the_suffix_of_the_result(
    extension: str, tmp_path: Path
) -> None:
    output = FileOutput(tmp_path / "clip", None, "x")

    assert output.write(b"data", extension) == tmp_path / f"clip.{extension}"
    assert not output.suffix_mismatch(extension)


@pytest.mark.parametrize("taken", ["clip.webp", "clip.jpg", "clip.png"])
def test_a_name_without_a_suffix_is_refused_if_the_file_it_becomes_exists(
    taken: str, tmp_path: Path
) -> None:
    (tmp_path / taken).write_bytes(b"mine")
    output = FileOutput(tmp_path / "clip", None, "x", ".webp")

    with pytest.raises(MuseProblem, match="already exists"):
        output.check()


def test_write_refuses_when_saved_file_differs_from_bytes_and_keeps_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from musectl.adapters import output as output_module

    real_create = output_module._create
    calls = 0

    def corrupt_create(path: Path, data: bytes) -> Path:
        nonlocal calls
        calls += 1
        return real_create(path, b"corrupted")

    monkeypatch.setattr(output_module, "_create", corrupt_create)
    target = tmp_path / "clip.mp3"
    output = FileOutput(target, None, "clip")

    with pytest.raises(MuseProblem) as exc:
        output.write(b"expected", "mp3")

    assert exc.value.problem.type.endswith("#capture-failed")
    assert "muse.ai chat" in exc.value.problem.detail
    assert str(target) in exc.value.problem.detail
    assert calls == 1
    assert target.read_bytes() == b"corrupted"


def test_write_warns_and_keeps_file_when_saved_file_cannot_be_read_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from musectl.adapters import output as output_module

    real_open = Path.open
    real_create = output_module._create
    calls = 0

    def count_create(path: Path, data: bytes) -> Path:
        nonlocal calls
        calls += 1
        return real_create(path, data)

    def unreadable(self: Path, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if mode == "rb":
            raise PermissionError(13, "cannot read back")
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(output_module, "_create", count_create)
    monkeypatch.setattr(Path, "open", unreadable)
    target = tmp_path / "clip.mp3"
    written = FileOutput(target, None, "clip").write(b"expected", "mp3")

    assert written == target
    assert calls == 1
    assert str(target) in capsys.readouterr().err
    monkeypatch.undo()
    assert target.read_bytes() == b"expected"


def test_write_hashes_saved_file_in_pieces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    real_digest = hashlib.file_digest
    digests = 0

    def spy_digest(fileobj, digest, /, **kwargs):
        nonlocal digests
        digests += 1
        return real_digest(fileobj, digest, **kwargs)

    monkeypatch.setattr(hashlib, "file_digest", spy_digest)
    monkeypatch.setattr(
        Path,
        "read_bytes",
        lambda self: pytest.fail("read_bytes loaded the whole file into memory"),
    )
    target = tmp_path / "clip.mp3"
    written = FileOutput(target, None, "clip").write(b"x" * 300_000, "mp3")
    assert written == target
    assert digests == 1
