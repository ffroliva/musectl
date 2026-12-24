"""Pure script-to-recognition word timing alignment."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from itertools import pairwise
from typing import Any

from musectl.domain.problem import timings_unmatched
from musectl.domain.speech import SpeechRequest

# At least half of the script tokens must match recognised tokens. Lower scores
# make interpolation too speculative to publish as alignment.
MIN_MATCH_RATIO = 0.5
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)


def _mask(text: str) -> str:
    """``text`` with marks and joiners as letters: ``\\w`` would split their words."""
    return "".join(
        "a" if c in "\u200c\u200d" or unicodedata.category(c)[0] == "M" else c
        for c in text
    )


def script_tokens(script: str) -> list[str]:
    """Words with their punctuation; between two words it belongs to the first."""
    tokens = []
    for chunk in script.split():
        starts = [match.start() for match in _WORD.finditer(_mask(chunk))]
        if starts:
            bounds = [0, *starts[1:], len(chunk)]
            tokens.extend(chunk[i:j] for i, j in pairwise(bounds))
    return tokens


def script_words(request: SpeechRequest) -> list[tuple[str, str | None]]:
    """``(token, speaker)`` for each spoken word of the script."""
    return [
        (token, speaker)
        for speaker, words in request.spoken_lines()
        for token in script_tokens(words)
    ]


def _norm(value: str) -> str:
    text = unicodedata.normalize("NFC", value)
    words = (text[m.start() : m.end()] for m in _WORD.finditer(_mask(text)))
    return "".join(words).replace("’", "'").casefold()


def align_words(
    script: list[str], recognized: list[tuple[str, float, float]], duration_ms: int
) -> list[dict[str, Any]]:
    """Align script tokens to recognised times, interpolating gaps linearly."""
    left, right = (
        [_norm(word) for word in script],
        [_norm(word) for word, _, _ in recognized],
    )
    matcher = SequenceMatcher(a=left, b=right, autojunk=False)
    mapped: dict[int, tuple[int, int]] = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for i, j in zip(range(i1, i2), range(j1, j2), strict=True):
                mapped[i] = _bounded(recognized[j][1], recognized[j][2], duration_ms)
    if not script or len(mapped) / len(script) < MIN_MATCH_RATIO:
        raise timings_unmatched(
            f"the recogniser matched {len(mapped)} of {len(script)} script words; "
            "scripts written without spaces between words, such as Chinese or "
            "Japanese, cannot be matched"
        )
    anchors = [
        (-1, (0, 0)),
        *sorted(mapped.items()),
        (len(script), (duration_ms, duration_ms)),
    ]
    for (li, (_, le)), (ri, (rs, _)) in pairwise(anchors):
        count = ri - li - 1
        for offset in range(count):
            start = max(0, min(duration_ms, le + round((rs - le) * offset / count)))
            end = max(
                start, min(duration_ms, le + round((rs - le) * (offset + 1) / count))
            )
            mapped[li + offset + 1] = (start, end)
    result = []
    previous = 0
    for index, text in enumerate(script):
        start, end = mapped[index]
        start = max(previous, min(duration_ms, start), 0)
        end = max(start, min(duration_ms, end))
        result.append({"text": text, "start_ms": start, "end_ms": end})
        previous = start
    return result


def words_payload(
    file: str,
    duration_ms: int,
    sha256: str,
    language: str,
    words: list[tuple[str, str | None]],
    recognized: list[tuple[str, float, float]],
) -> dict[str, object]:
    """The ``words/1`` object for one audio file."""
    rows = align_words([token for token, _ in words], recognized, duration_ms)
    for row, (_, speaker) in zip(rows, words, strict=True):
        if speaker is not None:
            row["speaker"] = speaker
    return {
        "schema": "words/1",
        "audio": {"file": file, "duration_ms": duration_ms, "sha256": sha256},
        "language": language,
        "provider": "muse",
        "source": "aligned",
        "words": rows,
    }


def _bounded(start: float, end: float, duration_ms: int) -> tuple[int, int]:
    low = max(0, min(duration_ms, round(start * 1000)))
    high = max(low, min(duration_ms, round(end * 1000)))
    return low, high
