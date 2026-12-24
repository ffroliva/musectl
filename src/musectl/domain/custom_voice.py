"""Voices a user names: a Muse voice with a speed and a style, and how a script uses them."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from musectl.domain.problem import invalid_input
from musectl.domain.speech import (
    DEFAULT_SPEED,
    Speaker,
    SpeechRequest,
    delivery_errors,
    is_speaker_name,
    is_voice,
)

NAME_MAX = 50


@dataclass(frozen=True)
class CustomVoice:
    name: str
    voice: str  # the Muse voice it is made from
    speed: int = DEFAULT_SPEED
    style: str | None = None

    def __post_init__(self) -> None:
        errors: list[str] = []
        if (
            len(self.name) > NAME_MAX
            or self.name != self.name.strip()
            or not is_speaker_name(self.name)
        ):
            errors.append(
                f"name must be 1 to {NAME_MAX} letters, digits, spaces or _ . ' -"
            )
        if not is_voice(self.voice):
            errors.append("voice has invalid characters")
        errors.extend(delivery_errors(self.speed, self.style))
        if errors:
            raise invalid_input("; ".join(errors))


def _key(name: str) -> str:
    return name.strip().casefold()


def find(voices: Iterable[CustomVoice], name: str) -> CustomVoice | None:
    """The custom voice called ``name``, compared without case."""
    return next((v for v in voices if _key(v.name) == _key(name)), None)


def add(
    voices: tuple[CustomVoice, ...],
    new: CustomVoice,
    catalog: Iterable[str],
    *,
    replace: bool,
) -> tuple[CustomVoice, ...]:
    """``voices`` with ``new``, in name order; ``catalog`` holds the names of Muse's voices."""
    muse = set(catalog)
    if _key(new.name) in map(_key, muse):
        raise invalid_input(f"{new.name} is the name of a Muse voice; choose another")
    if find(voices, new.voice):
        raise invalid_input(f"{new.voice} is a custom voice; give a Muse voice")
    if new.voice not in muse:
        raise invalid_input(
            f"{new.voice} is not in the saved voice list; "
            "copy a name from `musectl voice list`"
        )
    if (old := find(voices, new.name)) and not replace:
        raise invalid_input(f"{old.name} is already saved; --replace overwrites it")
    kept = (v for v in voices if v is not old)
    return tuple(sorted((*kept, new), key=lambda v: _key(v.name)))


def remove(voices: tuple[CustomVoice, ...], name: str) -> tuple[CustomVoice, ...]:
    old = find(voices, name)
    if old is None:
        raise invalid_input(
            f"there is no custom voice {name}; see `musectl voice custom list`"
        )
    return tuple(v for v in voices if v is not old)


def speech_request(
    text: str,
    voice: str | None,
    speakers: tuple[Speaker, ...],
    saved: tuple[CustomVoice, ...],
) -> SpeechRequest:
    """The request with each custom name replaced by its voice, speed and style."""
    one = find(saved, voice) if voice is not None else None
    if one is not None:
        return SpeechRequest(text, one.voice, speakers, one.speed, one.style)
    resolved: list[Speaker] = []
    speeds: list[int] = []
    for speaker in speakers:
        own = find(saved, speaker.voice)
        speeds.append(own.speed if own else DEFAULT_SPEED)
        resolved.append(
            replace(speaker, voice=own.voice, style=own.style) if own else speaker
        )
    if len(set(speeds)) > 1:
        each = ", ".join(f"{s.name} {n}" for s, n in zip(speakers, speeds, strict=True))
        raise invalid_input(f"Muse takes one speed per script; the voices have {each}")
    speed = speeds[0] if speeds else DEFAULT_SPEED
    return SpeechRequest(text, voice, tuple(resolved), speed)
