"""The Muse voice catalog: voices, filters and what changed between two readings."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from musectl.domain.problem import invalid_input

# Muse writes the gender in full; a user may give its first letter.
GENDERS = ("Masculine", "Feminine", "Neutral")


@dataclass(frozen=True)
class Voice:
    id: str  # `avocado_v2:...`, accepted by `voice tts --voice`
    name: str  # the alias, also accepted by `voice tts --voice`
    gender: str
    accent: str
    tone: str
    description: str


@dataclass(frozen=True)
class VoiceCatalog:
    fetched_at: datetime
    voices: tuple[Voice, ...]


@dataclass(frozen=True)
class VoiceChanges:
    added: tuple[Voice, ...] = ()
    removed: tuple[Voice, ...] = ()
    changed: tuple[Voice, ...] = ()  # the new version of a voice whose fields differ


def compare(old: Iterable[Voice], new: Iterable[Voice]) -> VoiceChanges:
    """What ``new`` adds, removes and changes, by voice id, each in name order."""
    before = {v.id: v for v in old}
    after = {v.id: v for v in new}

    def ordered(voices: Iterable[Voice]) -> tuple[Voice, ...]:
        return tuple(sorted(voices, key=lambda v: v.name.lower()))

    return VoiceChanges(
        added=ordered(v for i, v in after.items() if i not in before),
        removed=ordered(v for i, v in before.items() if i not in after),
        changed=ordered(v for i, v in after.items() if i in before and before[i] != v),
    )


def gender_of(value: str) -> str:
    """``M``, ``f`` or ``neutral`` as Muse writes it; refused (exit 2) otherwise."""
    wanted = value.strip().lower()
    for gender in GENDERS:
        if wanted in (gender[0].lower(), gender.lower()):
            return gender
    raise invalid_input("gender must be M, F, N, masculine, feminine or neutral")


@dataclass(frozen=True)
class VoiceFilter:
    """Which voices to show; every field given must match."""

    gender: str | None = None
    # Muse writes accents such as `English (UK)`: accent and tone match part of the value.
    accent: str | None = None
    tone: str | None = None
    words: tuple[str, ...] = ()  # each in the name or the description

    @classmethod
    def parse(
        cls,
        *,
        gender: str | None = None,
        accent: str | None = None,
        tone: str | None = None,
        search: str | None = None,
    ) -> VoiceFilter:
        """Refused (exit 2) before anything is read when a filter cannot match."""
        words = tuple(search.lower().split()) if search is not None else ()
        if search is not None and not words:
            raise invalid_input("search needs at least one word")
        return cls(
            gender_of(gender) if gender is not None else None,
            accent.strip().lower() if accent is not None else None,
            tone.strip().lower() if tone is not None else None,
            words,
        )

    def apply(self, voices: Iterable[Voice]) -> list[Voice]:
        """The matching voices, in name order."""

        def keeps(v: Voice) -> bool:
            text = f"{v.name} {v.description}".lower()
            return (
                (self.gender is None or v.gender == self.gender)
                and (self.accent is None or self.accent in v.accent.lower())
                and (self.tone is None or self.tone in v.tone.lower())
                and all(word in text for word in self.words)
            )

        return sorted((v for v in voices if keeps(v)), key=lambda v: v.name.lower())
