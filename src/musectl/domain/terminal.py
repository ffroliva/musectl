"""Sanitize untrusted terminal text while retaining line breaks."""

import re

_ANSI = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]{0,4096}(?:\x07|\x1b\\)?|\x1b"
)


def terminal_safe(text: str, max_len: int = 500, single_line: bool = False) -> str:
    text = _ANSI.sub("", text[: max_len + 8192])
    chars = []
    for char in text:
        code = ord(char)
        if 0xD800 <= code <= 0xDFFF:
            chars.append("�")
            continue
        if (
            code == 0x7F
            or 0x80 <= code <= 0x9F
            or 0x202A <= code <= 0x202E
            or 0x2066 <= code <= 0x2069
        ):
            continue
        if code < 0x20 and char not in ("\t", "\n"):
            continue
        if single_line and char == "\n":
            continue
        chars.append(char)
    result = "".join(chars)
    if len(result) > max_len:
        if max_len < 1:
            return ""
        return result[: max(0, max_len - 1)] + "…"
    return result
