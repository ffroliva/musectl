"""Validated voice generation requests."""

from __future__ import annotations

import re
from dataclasses import dataclass

from musectl.domain.conversation import ChatChoice, ChatTarget
from musectl.domain.media import MediaKind, Turn
from musectl.domain.problem import invalid_input
from musectl.domain.script import MAX_SCRIPT_CHARS, ScriptIssue, check_script

_NAME = re.compile(r"[\w .'-]+\Z")
_VOICE = re.compile(r"[\w .':-]+\Z")


def _allowed(value: str, pattern: re.Pattern[str]) -> bool:
    # Speaker lines are unquoted in the prompt, so a flag-like value would inject one.
    return bool(
        pattern.fullmatch(value) and not value.startswith("-") and " --" not in value
    )


@dataclass(frozen=True)
class Speaker:
    name: str
    voice: str


def parse_speaker(arg: str) -> Speaker:
    name, sep, voice = arg.partition("=")
    name, voice = name.strip(), voice.strip()  # line labels are stripped too
    if not sep or not _allowed(name, _NAME) or not _allowed(voice, _VOICE):
        raise invalid_input("speaker must be Name=Voice with valid name and voice")
    return Speaker(name, voice)


def _label(line: str) -> tuple[str, str] | None:
    """``(name, the rest after the colon)`` of a ``Name: words`` line, or None."""
    # Split, not a regex: optional spaces around a name that may hold spaces backtrack.
    name, _, words = line.partition(":")
    name = name.strip()
    if not words[:1].isspace() or not words.strip() or not _NAME.match(name):
        return None
    return name, words


def _tidy(line: str) -> str:
    label = _label(line)
    return f"{label[0]}:{label[1]}" if label else line


def _unnamed(line: str) -> str:
    """The line with its speaker's name replaced: names are not spoken.

    A short stand-in stays, so "S1" is not read as a digit and two turns do not
    join into one run of words.
    """
    label = _label(line)
    return f"x:{label[1]}" if label else line


def _script_issues(text: str, multi_speaker: bool) -> list[ScriptIssue]:
    spoken = "\n".join(map(_unnamed, text.split("\n"))) if multi_speaker else text
    found = set(check_script(spoken, multi_speaker=multi_speaker))
    found.discard(ScriptIssue.TOO_LONG)
    if len(text) > MAX_SCRIPT_CHARS:  # the labels are sent, so they count
        found.add(ScriptIssue.TOO_LONG)
    return sorted(found)


def _speaker_errors(text: str, speakers: tuple[Speaker, ...]) -> list[str]:
    errors: list[str] = []
    if len(speakers) < 2:
        errors.append("at least two speakers are required")
    names = [speaker.name for speaker in speakers]
    if not all(_allowed(name, _NAME) for name in names):
        errors.append("speaker name has invalid characters")
    if not all(_allowed(speaker.voice, _VOICE) for speaker in speakers):
        errors.append("speaker voice has invalid characters")
    if len(set(names)) != len(names):
        errors.append("speaker names must be distinct")
    errors.extend(_line_errors(text, dict.fromkeys(names)))
    return errors


def _turn_errors(
    lineno: int,
    label: tuple[str, str],
    declared: dict[str, None],
    reported_empty: bool,
) -> tuple[list[str], bool]:
    errors: list[str] = []
    name, words = label
    if name not in declared:
        errors.append(f"undeclared speaker: {name}")
    if not reported_empty and not any(ch.isalnum() for ch in words):
        errors.append(f"line {lineno}: speaker turn has no spoken words")
        reported_empty = True
    return errors, reported_empty


def _line_errors(text: str, declared: dict[str, None]) -> list[str]:
    """Each line is a declared speaker's with spoken words, and each speaker has one."""
    errors: list[str] = []
    spoken: set[str] = set()
    reported_empty = False
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        label = _label(line)
        if label is None:
            errors.append("every non-blank line must be Name: words")
            continue
        turn_errors, reported_empty = _turn_errors(
            lineno, label, declared, reported_empty
        )
        errors.extend(turn_errors)
        spoken.add(label[0])
    errors.extend(f"speaker does not speak: {n}" for n in declared if n not in spoken)
    return errors


@dataclass(frozen=True)
class SpeechRequest:
    text: str
    voice: str | None = None
    speakers: tuple[Speaker, ...] = ()

    def __post_init__(self) -> None:
        # One kind of line break, so every later step splits the turns alike.
        text = "\n".join(self.text.lstrip("\ufeff").splitlines())
        if self.speakers:
            text = "\n".join(map(_tidy, text.split("\n")))
        object.__setattr__(self, "text", text)
        errors: list[str] = []
        if bool(self.voice) == bool(self.speakers):
            errors.append("provide exactly one of voice or speakers")
        if self.voice is not None and not _allowed(self.voice, _VOICE):
            errors.append("voice has invalid characters")
        if self.speakers:
            errors.extend(_speaker_errors(text, self.speakers))
        if not text.strip():
            errors.append("text is empty")
        errors.extend(_script_issues(text, bool(self.speakers)))
        if errors:
            raise invalid_input("; ".join(dict.fromkeys(errors)))

    def prompt(self) -> str:
        quote = False
        pieces: list[str] = []
        for char in self.text:
            if char == '"':
                pieces.append("“" if not quote else "”")
                quote = not quote
            else:
                pieces.append(char)
        text = "".join(pieces)
        if self.speakers:
            speakers = "\n".join(
                f"--speaker {speaker.name}={speaker.voice}" for speaker in self.speakers
            )
            return f'Generate conversation:\n{speakers}\n--speed 100\n--format mp3\n--text "{text}"'
        assert self.voice is not None  # noqa: S101
        return f'Generate voice audio: --voice "{self.voice}" --speed 100 --format mp3 --text "{text}"'

    def spoken_lines(self) -> list[tuple[str | None, str]]:
        """``(speaker, words)`` of what is spoken; speaker names are not."""
        if not self.speakers:
            return [(None, self.text)]
        labels = map(_label, self.text.split("\n"))
        return [label for label in labels if label]

    def turn(self, chat: ChatTarget = ChatChoice.MAIN) -> Turn:
        return Turn(self.prompt(), MediaKind.AUDIO, 900.0, chat=chat)
