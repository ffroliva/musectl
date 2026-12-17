"""``musectl auth login|status|logout``."""

from __future__ import annotations

import argparse
import sys

from musectl import configurator
from musectl.application.routing import run_with_fallback
from musectl.cli import Deps, Result, require_transport
from musectl.domain.problem import (
    NO_CHAT_DETAIL,
    NO_SESSION_DETAIL,
    MuseProblem,
    invalid_input,
    not_logged_in,
)
from musectl.domain.profile import check_name
from musectl.domain.transport import Capability, Engine, Transport

_JSON_HELP = "print JSON"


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
        parser.add_argument("--json", action="store_true", help=_JSON_HELP)
        parser.set_defaults(
            handler={"login": _login, "status": _status, "logout": _logout}[name]
        )
    listing = commands.add_parser(
        "list", help="list the profiles, one Muse account each"
    )
    listing.add_argument("--json", action="store_true", help=_JSON_HELP)
    listing.set_defaults(offline=_list)
    use = commands.add_parser("use", help="make a profile the one commands use")
    use.add_argument("name", metavar="NAME", help="a profile from `musectl auth list`")
    use.add_argument("--json", action="store_true", help=_JSON_HELP)
    use.set_defaults(offline=_use)


def _current() -> tuple[str | None, str]:
    """The profile commands would use, or ``None`` and the reason there is none."""
    try:
        return configurator.profile(), ""
    except MuseProblem as exc:
        return None, exc.problem.detail


def _list(args: argparse.Namespace) -> Result:
    found = configurator.profiles()
    current, reason = _current()
    rows = [
        {"name": name, "signed_in": saved, "current": name == current}
        for name, saved in found
    ]
    lines = [
        f"{'*' if row['current'] else ' '} {row['name']}"
        f"{'' if row['signed_in'] else '  (not signed in)'}"
        for row in rows
    ]
    text = (
        "\n".join(lines) or "No profiles yet; run `musectl auth login --profile NAME`."
    )
    if rows and current is None:
        text += f"\nNo profile in use: {reason}."
    return Result({"status": "ok", "profiles": rows, "current": current}, text)


def _use(args: argparse.Namespace) -> Result:
    name = check_name(args.name)
    if name not in {found for found, _ in configurator.profiles()}:
        raise invalid_input(
            f"there is no profile {name}; sign in with `musectl auth login --profile {name}`"
        )
    for warning in configurator.config_store().set_value(
        "MUSECTL_PROFILE", name, local=False
    ):
        print(f"warning: {warning}", file=sys.stderr)
    return Result(
        {"status": "ok", "profile": name}, f"Commands now use profile {name}."
    )


async def _login(args: argparse.Namespace, deps: Deps) -> Result:
    require_transport(deps, Capability.SIGN_IN)
    kept, dropped = await deps.gateway.login(300.0)
    return Result(
        {
            "status": "ok",
            "profile": deps.profile,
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
        {
            "status": "ok",
            "profile": deps.profile,
            "logged_in": True,
            "transport": engine.value,
        },
        "Logged in to Muse.",
        transport=engine.value,
        fallback=bool(fell_back),
    )


async def _logout(args: argparse.Namespace, deps: Deps) -> Result:
    removed = await deps.gateway.logout()
    if deps.cache is not None:
        deps.cache().purge()
    return Result(
        {"status": "ok", "profile": deps.profile, "removed": removed},
        f"Local Muse session {'removed' if removed else 'not found'}; the Muse session itself is not revoked.",
    )
