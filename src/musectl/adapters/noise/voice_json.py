"""Parse the voice catalog reply (``GET /api/voice/available-voices``)."""

from musectl.domain.problem import protocol_changed
from musectl.domain.terminal import terminal_safe
from musectl.domain.voice import Voice

_UNEXPECTED_SHAPE = "voice catalog reply has an unexpected shape"
_FIELDS = ("gender", "accent", "tone")


def parse_voices(payload: object) -> tuple[Voice, ...]:
    """Every well-formed voice; entries without a text id and name are skipped."""
    result = payload.get("result") if isinstance(payload, dict) else None
    entries = result.get("voices") if isinstance(result, dict) else None
    if not isinstance(entries, list):
        raise protocol_changed(_UNEXPECTED_SHAPE)
    voices = tuple(v for entry in entries if (v := _voice(entry)) is not None)
    if not voices:  # an empty reply would be saved and served as the catalog
        raise protocol_changed("voice catalog reply contains no valid voices")
    return voices


def _voice(entry: object) -> Voice | None:
    if not isinstance(entry, dict):
        return None
    ident, name = entry.get("id"), entry.get("name")
    if not isinstance(ident, str) or not ident.strip():
        return None
    if not isinstance(name, str) or not name.strip():
        return None
    gender, accent, tone = (_text(entry.get(key), 40) for key in _FIELDS)
    return Voice(
        _text(ident, 200),
        _text(name, 100),
        gender,
        accent,
        tone,
        _text(entry.get("description"), 500),
    )


def _text(value: object, limit: int) -> str:
    return (
        terminal_safe(value, limit, single_line=True) if isinstance(value, str) else ""
    )
