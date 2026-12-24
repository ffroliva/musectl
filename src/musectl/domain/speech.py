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
# A style is quoted in the prompt: no character that could end the quotes.
_STYLE = re.compile(r"[^\W_ ](?:[^\W_]|[ ,.'-])*\Z")

DEFAULT_SPEED = 100
SPEED_MAX = 200
STYLE_MAX = 200
_NARRATOR = "Narrator"  # the label of one voice in the conversation form


def _allowed(value: str, pattern: re.Pattern[str]) -> bool:
    # Speaker lines are unquoted in the prompt, so a flag-like value would inject one.
    return bool(
        pattern.fullmatch(value) and not value.startswith("-") and " --" not in value
    )


def is_speaker_name(value: str) -> bool:
    return _allowed(value, _NAME)


def is_voice(value: str) -> bool:
    return _allowed(value, _VOICE)


def delivery_errors(speed: int, style: str | None) -> list[str]:
    errors: list[str] = []
    # A file can hold any JSON value, and `true` is an int in Python.
    if type(speed) is not int or not 1 <= speed <= SPEED_MAX:
        errors.append(f"speed must be a whole number from 1 to {SPEED_MAX}")
    if style is not None and not (len(style) <= STYLE_MAX and _allowed(style, _STYLE)):
        errors.append(
            f"style must be 1 to {STYLE_MAX} letters, digits, spaces or , . ' - on one "
            "line, start with a letter or digit, and hold no ' --'"
        )
    return errors


@dataclass(frozen=True)
class Speaker:
    name: str
    voice: str
    style: str | None = None  # how it speaks, in free words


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


def _script_issues(text: str, multi_speaker: bool, sent: int) -> list[ScriptIssue]:
    spoken = "\n".join(map(_unnamed, text.split("\n"))) if multi_speaker else text
    found = set(check_script(spoken, multi_speaker=multi_speaker))
    found.discard(ScriptIssue.TOO_LONG)
    if sent > MAX_SCRIPT_CHARS:  # the labels are sent, so they count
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
    speed: int = DEFAULT_SPEED
    style: str | None = None  # of the one voice; a speaker carries its own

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
        if self.style is not None and self.speakers:
            errors.append("a style for the whole text needs one voice")
        for style in (self.style, *(s.style for s in self.speakers)):
            errors.extend(delivery_errors(self.speed, style))
        labelled = self._labelled()
        if labelled != text and text.strip():
            errors.extend(_line_errors(labelled, {_NARRATOR: None}))
        errors.extend(_script_issues(text, bool(self.speakers), len(labelled)))
        if errors:
            raise invalid_input("; ".join(dict.fromkeys(errors)))

    def _labelled(self) -> str:
        """The text as sent: Muse takes a style only for a named speaker."""
        if self.style is None or self.speakers:
            return self.text
        return "\n".join(
            f"{_NARRATOR}: {line.strip()}" if line.strip() else line
            for line in self.text.split("\n")
        )

    def prompt(self) -> str:
        quote = False
        pieces: list[str] = []
        for char in self._labelled():
            if char == '"':
                pieces.append("“" if not quote else "”")
                quote = not quote
            else:
                pieces.append(char)
        text = "".join(pieces)
        speakers = self.speakers
        if self.voice is not None and self.style is not None:
            speakers = (Speaker(_NARRATOR, self.voice, self.style),)
        if speakers:
            lines = [f"--speaker {s.name}={s.voice}" for s in speakers]
            lines += [
                f'--speaker-description "{s.name}={s.style}"'
                for s in speakers
                if s.style is not None
            ]
            options = "\n".join(lines)
            return f'Generate conversation:\n{options}\n--speed {self.speed}\n--format mp3\n--text "{text}"'
        return f'Generate voice audio: --voice "{self.voice}" --speed {self.speed} --format mp3 --text "{text}"'

    def spoken_lines(self) -> list[tuple[str | None, str]]:
        """``(speaker, words)`` of what is spoken; speaker names are not."""
        if not self.speakers:
            return [(None, self.text)]
        labels = map(_label, self.text.split("\n"))
        return [label for label in labels if label]

    def turn(self, chat: ChatTarget = ChatChoice.MAIN) -> Turn:
        return Turn(self.prompt(), MediaKind.AUDIO, 900.0, chat=chat)
