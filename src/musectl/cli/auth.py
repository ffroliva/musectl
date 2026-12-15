"""``musectl auth login|status|logout``."""

from __future__ import annotations

import argparse
import sys

from musectl.application.routing import run_with_fallback
from musectl.cli import Deps, Result, require_transport
from musectl.domain.problem import (
    NO_CHAT_DETAIL,
    NO_SESSION_DETAIL,
    invalid_input,
    not_logged_in,
)
from musectl.domain.transport import Capability, Engine, Transport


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
    require_transport(deps, Capability.SIGN_IN)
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
    transport = Transport(deps.transport)
    if deps.session is None:
        if transport is Transport.NOISE:
            raise invalid_input("the Noise transport is not available")
        transport = Transport.BROWSER
    fell_back: list[str] = []

    async def attempt(engine: Engine) -> Engine:
        session = deps.session if engine is Engine.NOISE else deps.gateway
        assert session is not None  # noqa: S101 - engines come from the check above
        if not await session.check_session():
            raise not_logged_in(
                NO_SESSION_DETAIL if engine is Engine.NOISE else NO_CHAT_DETAIL
            )
        return engine

    def warn(line: str) -> None:
        fell_back.append(line)
        print(line, file=sys.stderr)

    engine = await run_with_fallback(
        Capability.SESSION_STATUS, transport, attempt, warn
    )
    return Result(
        {"status": "ok", "logged_in": True, "transport": engine.value},
        "Logged in to Muse.",
        transport=engine.value,
        fallback=bool(fell_back),
    )


async def _logout(args: argparse.Namespace, deps: Deps) -> Result:
    removed = await deps.gateway.logout()
    if deps.cache is not None:
        deps.cache().purge()
    return Result(
        {"status": "ok", "removed": removed},
        f"Local Muse session {'removed' if removed else 'not found'}; the Muse session itself is not revoked.",
    )
