import asyncio
from argparse import Namespace

import pytest

from musectl.application.generate import Artifact
from musectl.domain.inspect import Info
from musectl.domain.media import MediaKind
from musectl.domain.requests import MediaRequest


@pytest.mark.parametrize(
    ("kind", "command", "expected"),
    [
        (MediaKind.IMAGE, "t2i", "image t2i"),
        (MediaKind.IMAGE, "i2i", "image i2i"),
        (MediaKind.VIDEO, "t2v", "video t2v"),
        (MediaKind.VIDEO, "i2v", "video i2v"),
        (MediaKind.VIDEO, "r2v", "video r2v"),
    ],
)
def test_media_leaf_history_command(
    monkeypatch, tmp_path, deps, kind, command, expected
):
    from musectl.cli import image

    calls = []

    async def fake_generate(turn, **kwargs):
        calls.append(kwargs["run"])
        return Artifact(tmp_path / "made.webp", "webp", 1, Info("webp", 1, 1, None))

    monkeypatch.setattr(image, "generate", fake_generate)
    request = MediaRequest(kind, "prompt", "text", None, ())
    args = Namespace(
        out_file=None,
        out_dir=tmp_path,
        cost=False,
        aspect=None,
        chat="main",
        repeat=False,
    )
    asyncio.run(image.save_media(request, command, args, deps))
    assert calls[0].command == expected
