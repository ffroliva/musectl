import pytest

from musectl.domain.media_filter import MediaFilter, extension_of
from musectl.domain.problem import MuseProblem


def test_filter_parses_and_matches() -> None:
    images = MediaFilter.parse(["image"], [])
    assert images.matches("a.webp", "image", "image/webp")
    assert images.matches("a.bin", None, "image/png")
    assert not images.matches("a.mp4", "video", "video/mp4")

    documents = MediaFilter.parse(["document"], [])
    assert documents.matches("report", None, "application/pdf")
    assert documents.matches("a.md", None, None)
    assert documents.matches(
        "a", None, "application/vnd.openxmlformats-officedocument.wordprocessingml"
    )
    assert documents.matches("a", None, "text/plain")
    assert not documents.matches("a.png", None, None)

    by_ext = MediaFilter.parse([], [".HEIC", "Png"])
    assert by_ext.exts == frozenset({"heic", "png"})
    assert by_ext.matches("photo.HEIC", None, None)
    assert by_ext.matches("dir\\x.png", None, None)
    assert not by_ext.matches("x.webp", "image", None)

    assert MediaFilter.parse([], []).matches("anything", None, None)


def test_audio_without_kind_or_mime_matches_by_extension() -> None:
    audio = MediaFilter.parse(["audio"], [])
    assert audio.matches("voice.mp3", None, None)
    assert not audio.matches("voice.txt", None, None)
    assert MediaFilter.parse(["image"], []).matches("pic.webp", None, None)


def test_types_and_exts_both_apply() -> None:
    both = MediaFilter.parse(["image", "video"], ["mp4"])
    assert both.matches("a.mp4", "video", None)
    assert not both.matches("a.png", "image", None)


def test_unknown_type_is_invalid_input() -> None:
    with pytest.raises(MuseProblem) as exc:
        MediaFilter.parse(["picture"], [])
    assert exc.value.problem.exit_code == 2
    assert "image, video, audio, document" in exc.value.problem.detail


@pytest.mark.parametrize("ext", ["", ".", "toolongext", "p-g", "pn g", "png\n", "é"])
def test_bad_extension_is_invalid_input(ext: str) -> None:
    with pytest.raises(MuseProblem) as exc:
        MediaFilter.parse([], [ext])
    assert exc.value.problem.exit_code == 2


@pytest.mark.parametrize(
    ("name", "ext"),
    [
        ("a.PNG", "png"),
        ("a", ""),
        (".hidden", ""),
        ("x/y.tar.gz", "gz"),
        ("a\\b.md", "md"),
    ],
)
def test_extension_of(name: str, ext: str) -> None:
    assert extension_of(name) == ext
