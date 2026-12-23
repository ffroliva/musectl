"""The word timings of a saved audio file."""

from __future__ import annotations

import json
from pathlib import Path

from musectl.application.ports import TimingsStore, WordAligner
from musectl.domain.problem import MuseProblem, timings_failed, timings_unmatched
from musectl.domain.word_timings import words_payload


def sidecar_path(audio: Path) -> Path:
    return audio.with_name(audio.name + ".words.json")


def write_timings(
    aligner: WordAligner,
    store: TimingsStore,
    audio: Path,
    words: list[tuple[str, str | None]],
) -> Path:
    """Align ``words`` with ``audio`` and write the sidecar; the audio always stays."""
    target = sidecar_path(audio)
    try:
        duration, language, recognised = aligner.align(audio)
        payload = words_payload(
            audio.name, duration, store.sha256(audio), language, words, recognised
        )
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        store.write(target, (text + "\n").encode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - paid-for audio: name it
        raise _problem(exc, audio) from None
    return target


def _problem(exc: Exception, audio: Path) -> MuseProblem:
    kind, reason = timings_failed, type(exc).__name__  # a message may carry anything
    if isinstance(exc, MuseProblem):
        reason = exc.problem.detail
        if exc.problem.type.endswith("#" + timings_unmatched.slug):
            kind = timings_unmatched
    return kind(f"{reason}; the audio is saved: {audio}")
