"""Pre-flight checks on a TTS script, run before any Muse quota is spent.

Adapted from dtthaison/muse-mcp ``internal/prompt/voice.go`` (MIT, Son Doan).
Difference: speaker labels are required, not refused, in a multi-speaker script.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from enum import StrEnum
from html.entities import html5
from itertools import pairwise

MAX_SCRIPT_CHARS = 4000


class ScriptIssue(StrEnum):
    DIGITS = "contains digits: write numbers, prices, dates and units in words"
    CURRENCY = "contains %, $ or another currency symbol: write it out in words"
    LINK = "contains a link or email address: say it in words or leave it out"
    ENTITY = "contains an HTML entity: write the character itself"
    EMOJI = "contains emoji: they are skipped or read out as names"
    TAGS = "contains brackets or tags like [whispers]: remove the tags"
    MARKDOWN = "contains markdown: write plain spoken text"
    SHOUTING = "contains consecutive words in capitals: a voice may spell them out"
    SPEAKER_LABELS = "contains speaker labels like 'Lan:': labels are read aloud in a single-voice clip"
    TOO_LONG = (
        f"is longer than {MAX_SCRIPT_CHARS} characters: split it into several clips"
    )


_DIGIT = re.compile(r"\d")
_CURRENCY = re.compile(r"[%$€£¥₫]")
# An address, written so that no two parts can match the same characters.
_LINK = re.compile(r"(?i)https?://|www\.|\S@\S(?:[^\s@.]|\.(?!\w))*@?\.\w")
# The chat may decode a numeric or HTML5 named character reference.
_ENTITY = re.compile(r"&(?:(?:#\d+|#[xX][0-9a-fA-F]+);|([a-zA-Z][a-zA-Z0-9]*;))")
_TAG = re.compile(r"[\[\]<>{}]")
# Indents skip no line break: ``^\s*`` is quadratic on blank lines.
_MARKDOWN = re.compile(r"\*\*|__|`|^[^\S\n]*(?:#{1,6}\s|[-*]\s)", re.MULTILINE)
_SPEAKER_LABEL = re.compile(
    r"^[^\S\n]*([^\W\d_](?:(?![\d_])[\w ]){0,20}):\s", re.MULTILINE
)
_LETTERS = re.compile(r"[^\W\d_]+")


def has_html_entity(text: str) -> bool:
    """Whether ``text`` contains an HTML character reference the chat may decode."""
    return any(
        (name := m.group(1)) is None or name in html5 for m in _ENTITY.finditer(text)
    )


def _has_emoji(text: str) -> bool:
    return any(_is_emoji(ch) for ch in text)


def _is_too_long(text: str) -> bool:
    return len(text) > MAX_SCRIPT_CHARS


def check_script(text: str, *, multi_speaker: bool = False) -> frozenset[ScriptIssue]:
    found = {issue for issue, check in _CHECKS if check(text)}
    if not multi_speaker and _has_speaker_label(text):
        found.add(ScriptIssue.SPEAKER_LABELS)
    return frozenset(found)


# Symbol blocks and the emoji of the older technical blocks. Above 0x1FAFF is CJK.
_EMOJI = (
    (0x1F000, 0x1FAFF),
    (0x2600, 0x27BF),
    (0x231A, 0x231B),
    (0x25FD, 0x25FE),
    (0x23E9, 0x23FA),
    (0x2B05, 0x2B07),
    (0x2B1B, 0x2B1C),
    (0x2B50, 0x2B55),
    (0xFE0F, 0xFE0F),  # "show as emoji", after an older symbol
)


def _is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return any(low <= cp <= high for low, high in _EMOJI)


def _has_speaker_label(text: str) -> bool:
    return any(m.group(1)[0].isupper() for m in _SPEAKER_LABEL.finditer(text))


def _has_shouting(text: str) -> bool:
    # Two whitespace-adjacent all-caps words; a lone acronym ("FBI") is fine.
    caps = [_is_caps_word(tok) for tok in text.split()]
    return any(a and b for a, b in pairwise(caps))


def _is_caps_word(token: str) -> bool:
    letters = "".join(_LETTERS.findall(token))
    return len(letters) >= 2 and letters.isupper()


_CHECKS: tuple[tuple[ScriptIssue, Callable[[str], object]], ...] = (
    (ScriptIssue.DIGITS, _DIGIT.search),
    (ScriptIssue.CURRENCY, _CURRENCY.search),
    (ScriptIssue.LINK, _LINK.search),
    (ScriptIssue.EMOJI, _has_emoji),
    (ScriptIssue.ENTITY, has_html_entity),
    (ScriptIssue.TAGS, _TAG.search),
    (ScriptIssue.MARKDOWN, _MARKDOWN.search),
    (ScriptIssue.SHOUTING, _has_shouting),
    (ScriptIssue.TOO_LONG, _is_too_long),
)
