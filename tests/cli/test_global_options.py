"""``--transport`` and ``--env-file`` are accepted before and after the subcommand."""

import argparse
from unittest.mock import patch

import pytest

from musectl.cli import build_parser

_VALUES = {"--transport": "noise", "--env-file": "x.env"}


def _leaves(parser: argparse.ArgumentParser, path: tuple[str, ...] = ()):
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if not groups:
        yield path
    for group in groups:
        for name, child in group.choices.items():
            yield from _leaves(child, (*path, name))


# Positionals and required options that make a leaf parse.
_REQUIRED: dict[tuple[str, ...], list[str]] = {
    ("auth", "use"): ["work"],
    ("demo",): ["voice"],
    ("config", "get"): ["K"],
    ("config", "set"): ["K", "v"],
    ("config", "unset"): ["K"],
    ("settings", "set"): ["theme", "Blue"],
    ("voice", "tts"): ["text", "--voice", "Helio"],
    ("voice", "custom", "create"): ["Marcus", "--voice", "Helio"],
    ("voice", "custom", "delete"): ["Marcus"],
    ("voice", "timings-model"): [],
    ("image", "t2i"): ["p"],
    ("image", "i2i"): ["p", "--ref", "r.png"],
    ("video", "t2v"): ["p"],
    ("video", "i2v"): ["r.png", "p"],
    ("video", "r2v"): ["p", "--ref", "r.png"],
    ("chat", "show"): ["id"],
    ("chat", "send"): ["hello"],
    ("chat", "delete"): ["id"],
    ("history", "show"): ["12"],
    ("search",): ["words"],
    ("mcp", "setup"): ["--target", "claude-desktop"],
    ("library", "get"): ["workspace/a.png"],
    ("files", "get"): ["workspace/a.txt"],
    ("goals", "show"): ["goal-1"],
    ("tasks", "pause"): ["frost"],
    ("tasks", "resume"): ["frost"],
    ("connectors", "show"): ["shed"],
}
_PARSER = build_parser()
LEAVES = list(_leaves(_PARSER))


def _parse(argv: list[str]) -> argparse.Namespace:
    return _PARSER.parse_args(argv)


def test_each_parse_gets_fresh_arguments_without_rebuilding_the_parser() -> None:
    with patch(f"{__name__}.build_parser", wraps=build_parser) as build:
        first = _parse(["--transport", "noise", "chat", "list"])
        second = _parse(["chat", "list"])
    assert first is not second
    assert first.transport == "noise"
    assert not hasattr(second, "transport")
    assert build.call_count == 0


@pytest.mark.parametrize("leaf", LEAVES, ids=" ".join)
@pytest.mark.parametrize("option", ["--transport", "--env-file"])
def test_every_leaf_accepts_each_global_option_in_both_positions(
    leaf: tuple[str, ...], option: str
) -> None:
    value = _VALUES[option]
    rest = _REQUIRED.get(leaf, [])
    dest = option.lstrip("-").replace("-", "_")
    before = _parse([option, value, *leaf, *rest])
    after = _parse([*leaf, *rest, option, value])
    assert getattr(before, dest) == getattr(after, dest) == value


def test_a_global_option_left_out_is_absent_not_none_so_the_root_value_survives() -> (
    None
):
    args = _parse(["--transport", "noise", "chat", "list"])
    assert args.transport == "noise"
    assert not hasattr(_parse(["chat", "list"]), "transport")


def test_the_later_position_wins_when_both_are_given() -> None:
    args = _parse(["--transport", "noise", "chat", "list", "--transport", "browser"])
    assert args.transport == "browser"


def test_a_bad_value_is_refused_after_the_subcommand_too() -> None:
    from musectl.cli import _UsageError

    with pytest.raises(_UsageError):
        _parse(["chat", "list", "--transport", "pigeon"])


def test_the_chosen_transport_reads_either_position(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from musectl.cli import _chosen_transport

    monkeypatch.delenv("MUSECTL_TRANSPORT", raising=False)
    assert (
        _chosen_transport(_parse(["chat", "list", "--transport", "noise"])) == "noise"
    )
    assert (
        _chosen_transport(_parse(["--transport", "browser", "chat", "list"]))
        == "browser"
    )


@pytest.mark.parametrize("leaf", LEAVES, ids=" ".join)
def test_every_leaf_accepts_debug_wire_in_both_positions(
    leaf: tuple[str, ...],
) -> None:
    rest = _REQUIRED.get(leaf, [])
    assert _parse(["--debug-wire", *leaf, *rest]).debug_wire is True
    assert _parse([*leaf, *rest, "--debug-wire"]).debug_wire is True
