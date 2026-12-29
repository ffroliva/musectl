"""Hides links in a reply that is quoted in a problem."""

from __future__ import annotations

import re

# A reply can quote links, with or without a scheme; a detail never carries one.
# Read one whitespace-free token at a time with anchored, possessive patterns,
# so a long run of text is never backtracked over.
_TOKEN = re.compile(r"\S+")
_WWW = re.compile(r"\bwww\.\S")
_HOST_PATH = re.compile(r"(?<![\w.-])[\w.-]++/")  # a dotted run up to a slash
_WORD = re.compile(r"\w")


def _link_start(token: str) -> int | None:
    """Where the first link in ``token`` starts; a link runs to its end."""
    if "://" in token[1:-1]:
        return 0
    starts = [m.start() for m in [_WWW.search(token)] if m]
    for run in _HOST_PATH.finditer(token):
        # A host starts at the first word after the run's last "..", has a dot
        # and does not end with one.
        host = run.group()[:-1].rsplit("..", 1)[-1]
        word = _WORD.search(host)
        if word and "." in host[word.start() :] and not host.endswith("."):
            starts.append(run.end() - 1 - len(host) + word.start())
            break
    return min(starts, default=None)


def _unlink_token(match: re.Match[str]) -> str:
    token = match.group()
    at = _link_start(token)
    return token if at is None else token[:at] + "[link]"


def without_links(text: str) -> str:
    """``text`` with each link, and the rest of its token, as ``[link]``."""
    return _TOKEN.sub(_unlink_token, text)
