"""Save a bundled sample the way a generation saves its result."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from musectl.application.ports import Output
from musectl.demo._files import read_sample
from musectl.domain.inspect import Info, inspect
from musectl.domain.media import MediaKind
from musectl.domain.problem import MuseProblem, invalid_input


@dataclass(frozen=True)
class Sample:
    kind: MediaKind
    file: str  # under docs/assets
    command: str  # what generated it

    @property
    def reduced(self) -> bool:
        """The website's smaller copy, not the file that Muse returned."""
        return self.kind is not MediaKind.AUDIO

    @property
    def suffix(self) -> str:
        return Path(self.file).suffix


SAMPLES = {
    "voice": Sample(
        MediaKind.AUDIO,
        "voices/harbour-lights.mp3",
        'musectl voice tts "The harbour lights came on one after another." --voice Helio',
    ),
    "image": Sample(
        MediaKind.IMAGE,
        "examples/bridge.webp",
        'musectl image t2i "A stone bridge over a quiet river at dawn" --aspect 16:9',
    ),
    "video": Sample(
        MediaKind.VIDEO,
        "clips/paper-lantern.mp4",
        'musectl video t2v "A paper lantern rising into a night sky" --aspect 9:16',
    ),
}


@dataclass(frozen=True)
class Demo:
    path: Path
    size: int
    format: str
    info: Info | None  # None for audio
    command: str


def demo(sample: Sample, output: Output) -> Demo:
    output.check()
    data = read_sample(sample.file)
    format = sample.suffix.lstrip(".")
    try:
        path = output.write(data, format)
    except MuseProblem:
        # Its advice is for a generation: the result is still in the chat.
        raise invalid_input("could not write the sample") from None
    info = None if sample.kind is MediaKind.AUDIO else inspect(sample.kind, data)
    return Demo(path, len(data), format, info, sample.command)
