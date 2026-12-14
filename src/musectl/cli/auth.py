"""``musectl auth login|status|logout``."""

from __future__ import annotations

import argparse

from musectl.cli import Deps, Result
from musectl.domain.problem import NO_CHAT_DETAIL, not_logged_in


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``auth`` group."""
    auth = sub.add_parser("auth", help="manage the Muse session")
    commands = auth.add_subparsers(dest="auth_command", required=True)
    for name, summary in (
        ("login", "sign in to Muse in a browser window"),
        ("status", "check that the saved session still works"),
        ("logout", "remove the local session"),
    ):
        parser = commands.add_parser(name, help=summary)
        parser.add_argument("--json", action="store_true", help="print JSON")
        parser.set_defaults(
            handler={"login": _login, "status": _status, "logout": _logout}[name]
        )


async def _login(args: argparse.Namespace, deps: Deps) -> Result:
    kept, dropped = await deps.gateway.login(300.0)
    return Result(
        {
            "status": "ok",
            "logged_in": True,
            "cookie_domains_kept": kept,
            "cookie_domains_dropped": dropped,
        },
        "Logged in to Muse.\n"
        f"Cookies kept for: {', '.join(kept) or 'none'}\n"
        f"Cookies dropped for: {', '.join(dropped) or 'none'}",
    )


async def _status(args: argparse.Namespace, deps: Deps) -> Result:
    if not await deps.gateway.check_session():
        raise not_logged_in(NO_CHAT_DETAIL)
    return Result({"status": "ok", "logged_in": True}, "Logged in to Muse.")


async def _logout(args: argparse.Namespace, deps: Deps) -> Result:
    removed = await deps.gateway.logout()
    return Result(
        {"status": "ok", "removed": removed},
        f"Local Muse session {'removed' if removed else 'not found'}; the Muse session itself is not revoked.",
    )
