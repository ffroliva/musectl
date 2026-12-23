"""``musectl docs``: read the documentation, offline."""

from __future__ import annotations

import argparse
import difflib
import re
from dataclasses import replace

from musectl.cli import Result
from musectl.domain.problem import MuseProblem, invalid_input

MAX_MATCHES = 20
_NOT_PROSE = ("#", "|", "<", ">", "!", "[!", "- ", "* ", "---")


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add ``docs``."""
    leaf = sub.add_parser("docs", help="list, print or search the documentation")
    what = leaf.add_mutually_exclusive_group()
    what.add_argument(
        "topic", nargs="?", metavar="TOPIC", help="page or problem type to print"
    )
    what.add_argument(
        "--search", metavar="TERM", help="print the lines holding every word of TERM"
    )
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(offline=_docs)  # needs no gateway


PROBLEMS = "problems.md"


def _slug(name: str) -> str:
    """The topic of a page: its file name, without the folder."""
    name = name.removeprefix("reference/")
    return name.lower().replace("_", "-").removesuffix(".md")


def _summary(text: str) -> str:
    """The first sentence of the first paragraph, without markdown marks."""
    fenced, paragraph = False, []
    for line in map(str.strip, text.splitlines()):
        if line.startswith("```"):
            fenced = not fenced
        elif line and not fenced and not line.startswith(_NOT_PROSE):
            paragraph.append(line)
        elif paragraph:
            break
    plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", " ".join(paragraph))
    plain = plain.replace("**", "").replace("`", "")
    head, stop, _ = plain.partition(". ")
    return head + stop.strip()


def _refuse(detail: str) -> MuseProblem:
    problem = invalid_input(detail).problem
    return MuseProblem(
        replace(problem, remediation="Run `musectl docs` to list the topics.")
    )


def _find(wanted: str, names: dict[str, str]) -> str:
    """The slug ``wanted`` names: exactly, or as the only one it starts."""
    slug = _slug(wanted.removeprefix("docs/"))
    if slug in names:
        return slug
    starting = [name for name in names if slug and name.startswith(slug)]
    if len(starting) == 1:
        return starting[0]
    if starting:
        raise _refuse(f"ambiguous topic {wanted!r}: {', '.join(starting)}")
    close = difflib.get_close_matches(slug, names)
    hint = f"; did you mean {', '.join(close)}?" if close else ""
    raise _refuse(f"unknown topic {wanted!r}{hint}")


def _docs(args: argparse.Namespace) -> Result:
    from musectl import configurator

    pages = configurator.docs_pages()
    if args.search is not None:
        return _search(args.search, pages)
    names = {_slug(name): name for name in pages}
    if args.topic is not None:
        problem = _problem_section(args.topic, pages.get(PROBLEMS, ""))
        if problem:
            return _page(args.topic, PROBLEMS, problem)
        topic = _find(args.topic, names)
        return _page(topic, names[topic], pages[names[topic]])
    topics = [
        {"topic": slug, "file": f"docs/{name}", "summary": _summary(pages[name])}
        for slug, name in names.items()
    ]
    width = max(map(len, names), default=0)
    return Result(
        {"status": "ok", "topics": topics},
        "\n".join(f"{t['topic']:<{width}}  {t['summary']}".rstrip() for t in topics),
    )


def _page(topic: str, name: str, content: str) -> Result:
    return Result(
        {"status": "ok", "topic": topic, "file": f"docs/{name}", "content": content},
        content.rstrip("\n"),
    )


def _problem_section(slug: str, page: str) -> str:
    """The part of the problems page about ``slug``; empty if it is no problem type."""
    _, heading, rest = page.partition(f"\n## {slug}\n")
    return (
        heading.lstrip("\n") + rest.partition("\n## ")[0].rstrip("\n")
        if heading
        else ""
    )


def _search(term: str, pages: dict[str, str]) -> Result:
    words = term.casefold().split()
    if not words:
        raise _refuse("the search term is empty")
    matches = [
        {"file": f"docs/{name}", "line": number, "text": line.strip()}
        for name, text in pages.items()
        for number, line in enumerate(text.splitlines(), 1)
        if all(word in line.casefold() for word in words)
    ]
    shown = matches[:MAX_MATCHES]
    lines = [f"{m['file']}:{m['line']}: {m['text']}" for m in shown]
    if len(matches) > len(shown):
        lines.append(
            f"{len(matches) - len(shown)} more lines match; narrow the search."
        )
    return Result(
        {"status": "ok", "matches": shown, "total": len(matches)},
        "\n".join(lines) or f"No line matches {term!r}.",
    )
