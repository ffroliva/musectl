"""``musectl mcp``: serve musectl's tools over stdio, or add the server to a client."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from musectl import configurator
from musectl.cli import Deps, Result
from musectl.domain.guards import parse_no_spend, withholds_content
from musectl.domain.problem import invalid_input
from musectl.mcp import setup as client_setup


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``mcp`` group."""
    group = sub.add_parser("mcp", help="serve musectl to an MCP client")
    commands = group.add_subparsers(dest="mcp_command", required=True)
    leaf = commands.add_parser("run", help="run the MCP server on stdin and stdout")
    leaf.add_argument(
        "--no-spend", action="store_true", help="offer no tool that spends quota"
    )
    leaf.add_argument(
        "--no-content-reads",
        action="store_true",
        help="remove the tools that read chats, Feed, library and files",
    )
    leaf.add_argument(
        "--root",
        type=Path,
        help="folder for files the tools write (default: ./musectl-output)",
    )
    leaf.add_argument(
        "--max-generations",
        type=int,
        default=10,
        metavar="N",
        help="per-process limit for tools that generate media (default: 10)",
    )
    leaf.add_argument("--json", action="store_true", help="print JSON")
    leaf.set_defaults(handler=_run)

    setup = commands.add_parser(
        "setup", help="add the musectl server to an MCP client's configuration"
    )
    setup.add_argument(
        "--target",
        required=True,
        choices=client_setup.TARGETS,
        help="the client to configure",
    )
    setup.add_argument("--json", action="store_true", help="print JSON")
    setup.set_defaults(offline=_setup)  # needs no gateway


def _setup(args: argparse.Namespace) -> Result:
    path, changed = client_setup.apply(args.target)
    text = (
        f"Added the musectl server to {path}. Restart the client to load it."
        if changed
        else f"{path} already has a musectl entry; it was left unchanged."
    )
    text += (
        "\nGeneration tools are off unless the entry sets MUSECTL_MCP_SPEND to true, 1 "
        "or yes."
    )
    data: dict[str, object] = {
        "status": "ok",
        "target": args.target,
        "config": str(path),
        "changed": changed,
    }
    return Result(data, text)


async def _run(args: argparse.Namespace, deps: Deps) -> Result:
    if args.max_generations < 1:
        raise invalid_input("--max-generations must be at least 1")
    from musectl.mcp import server  # the SDK loads only for this command

    # A client's tick-box arrives here. Not every client documents how it writes a boolean:
    # anything but a clear yes, an unsubstituted ${...} literal included, spends nothing.
    spend = os.environ.get("MUSECTL_MCP_SPEND")
    refused = spend is None or spend.lower() not in ("true", "1", "yes")
    owner_refuses = parse_no_spend(configurator.resolve_setting("MUSECTL_NO_SPEND"))
    settings = server.McpSettings(
        args.root or Path.cwd() / "musectl-output",
        args.no_spend or refused or owner_refuses,
        args.max_generations,
        args.no_content_reads
        or withholds_content(os.environ.get("MUSECTL_MCP_NO_CONTENT_READS")),
    )
    # The server keeps the profile it started on, even if the settings change while it runs.
    configurator.use_profile(deps.profile)
    await server.serve_stdio(server.build_server(settings, deps))
    return Result({"status": "ok"}, "MCP server stopped.")
