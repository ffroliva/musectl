from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from musectl.domain.media import MediaKind, Turn
from musectl.domain.problem import MuseProblem
from musectl.domain.requests import ImageFile, MediaRequest

IMAGE, VIDEO = MediaKind.IMAGE, MediaKind.VIDEO
PNG = b"\x89PNG\r\n\x1a\n"


REF = ImageFile(Path("ref.png"), PNG)  # never on disk: the domain does no I/O


@pytest.fixture
def ref() -> ImageFile:
    return REF


@pytest.mark.parametrize(
    ("kind", "mode", "prompt", "with_aspect", "without_aspect"),
    [
        (
            IMAGE,
            "text",
            "a fox",
            "Generate an image, aspect ratio 16:9: a fox",
            "Generate an image: a fox",
        ),
        (
            IMAGE,
            "edit",
            "add snow",
            "Edit the attached image into a new image, aspect ratio 16:9: add snow",
            "Edit the attached image into a new image: add snow",
        ),
        (
            VIDEO,
            "text",
            "a fox",
            "Generate a video, aspect ratio 16:9: a fox",
            "Generate a video: a fox",
        ),
        (
            VIDEO,
            "animate",
            "it blinks",
            (
                "Animate the attached image into a video, aspect ratio 16:9, "
                "using it as the first frame: it blinks"
            ),
            (
                "Animate the attached image into a video, "
                "using it as the first frame: it blinks"
            ),
        ),
        (
            VIDEO,
            "animate",
            "",
            (
                "Animate the attached image into a video, aspect ratio 16:9, "
                "using it as the first frame"
            ),
            "Animate the attached image into a video, using it as the first frame",
        ),
        (
            VIDEO,
            "reference",
            "they dance",
            (
                "Generate a video, aspect ratio 16:9, using the attached images as "
                "references (not as the first frame): they dance"
            ),
            (
                "Generate a video, using the attached images as references "
                "(not as the first frame): they dance"
            ),
        ),
    ],
)
def test_prompt_wording(kind, mode, prompt, with_aspect, without_aspect, ref):
    files = () if mode == "text" else (ref,)
    for aspect, expected in (("16:9", with_aspect), (None, without_aspect)):
        request = MediaRequest(kind, prompt, mode, aspect, files)
        assert request.turn().prompt == expected


def test_turn_carries_kind_files_and_deadline(ref):
    image = MediaRequest(IMAGE, "x", "edit", files=(ref, ref)).turn()
    assert image == Turn(image.prompt, IMAGE, 600.0, (ref.path, ref.path))
    video = MediaRequest(VIDEO, "x", "text").turn()
    assert video == Turn(video.prompt, VIDEO, 1200.0)


@pytest.mark.parametrize("header", [PNG, b"\xff\xd8\xff\xe0", b"RIFF\0\0\0\0WEBPVP8 "])
def test_png_jpeg_and_webp_files_are_accepted(header):
    image = ImageFile(Path("in"), header)
    assert MediaRequest(IMAGE, "x", "edit", files=(image,)).files == (image,)


@pytest.mark.parametrize(
    ("kind", "mode", "count", "message"),
    [
        (IMAGE, "text", 1, "text mode takes no image file"),
        (IMAGE, "edit", 0, "edit takes at least one image file"),
        (VIDEO, "reference", 0, "reference takes at least one image file"),
        (VIDEO, "animate", 0, "animate takes exactly one image file"),
        (VIDEO, "animate", 2, "animate takes exactly one image file"),
        (IMAGE, "animate", 1, "image cannot animate"),
        (VIDEO, "edit", 1, "video cannot edit"),
    ],
)
def test_file_count_and_mode_are_checked(kind, mode, count, message, ref):
    with pytest.raises(MuseProblem) as exc:
        MediaRequest(kind, "x", mode, files=(ref,) * count)
    assert exc.value.problem.type.endswith("#invalid-input")
    assert exc.value.problem.detail == message


@pytest.mark.parametrize(
    ("kind", "aspect"), [(IMAGE, "4:3"), (VIDEO, "1:1"), (VIDEO, "")]
)
def test_unsupported_aspect_is_refused(kind, aspect):
    with pytest.raises(MuseProblem) as exc:
        MediaRequest(kind, "x", "text", aspect)
    assert exc.value.problem.detail == f"unsupported aspect ratio for {kind}: {aspect}"


def test_every_problem_is_listed_at_once():
    text, missing = Path("notes.png"), Path("missing.png")
    files = (ImageFile(text, b"not an image"), ImageFile(missing, None))
    with pytest.raises(MuseProblem) as exc:
        MediaRequest(IMAGE, "  ", "edit", "4:3", files)
    assert exc.value.problem.detail == "; ".join(
        [
            "prompt is empty",
            "unsupported aspect ratio for image: 4:3",
            f"not a PNG, JPEG or WebP image: {text}",
            f"cannot read image file: {missing}",
        ]
    )


@pytest.mark.parametrize(
    "prompt",
    [
        "[Shot 1](https://example.com/a) waves",
        "fish &amp; chips",
        "a knight&#39;s horse",
    ],
)
def test_a_prompt_the_chat_may_show_differently_is_refused_before_it_is_sent(prompt):
    with pytest.raises(MuseProblem) as raised:
        MediaRequest(MediaKind.IMAGE, prompt, "text")
    assert (
        raised.value.problem.detail
        == "prompt has a markdown link or an HTML entity: write it as plain text"
    )


def test_request_and_image_file_are_frozen(ref):
    request = MediaRequest(IMAGE, "a fox", "text")
    for obj, field in ((ref, "head"), (request, "prompt")):
        with pytest.raises(FrozenInstanceError):
            setattr(obj, field, "other")


@pytest.mark.parametrize(
    "prompt", ["fish & chips; a [quiet] street (at dusk)", "AT&T logo"]
)
def test_ordinary_brackets_and_ampersands_are_accepted(prompt):
    MediaRequest(MediaKind.IMAGE, prompt, "text")


def test_text_like_r_and_d_is_not_an_entity():
    request = MediaRequest(IMAGE, "R&D; lab", "text", None, ())
    assert request.prompt == "R&D; lab"


@pytest.mark.parametrize("prompt", ["&amp;", "&#39;", "&#x41;", "&sup2;"])
def test_real_entities_still_refused(prompt):
    with pytest.raises(MuseProblem) as exc:
        MediaRequest(IMAGE, prompt, "text")
    assert exc.value.problem.type.endswith("#invalid-input")


@pytest.mark.parametrize("prompt", ["&#XAB;", "Tag &#X41; here"])
def test_capital_x_hex_entity_refused(prompt):
    with pytest.raises(MuseProblem) as exc:
        MediaRequest(IMAGE, prompt, "text")
    assert exc.value.problem.type.endswith("#invalid-input")


def test_hex_without_x_is_not_an_entity():
    request = MediaRequest(IMAGE, "code &#beef; here", "text")
    assert request.prompt == "code &#beef; here"
