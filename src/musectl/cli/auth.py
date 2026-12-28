"""``musectl auth login|status|logout``."""

from __future__ import annotations

import argparse
import sys
from contextlib import nullcontext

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
from musectl.domain.profile import (
    account_fingerprint,
    check_name,
    choose_profile,
    same_account,
)
from musectl.domain.transport import Capability, Engine, Transport

_JSON_HELP = "print JSON"


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``auth`` group."""
    auth = sub.add_parser("auth", help="manage the Muse session")
    commands = auth.add_subparsers(dest="auth_command", required=True)
    for name, summary in (
        ("login", "sign in to Muse in a browser window"),
        ("status", "check that the saved session still works"),
        ("logout", "delete a profile: its session, history and cache"),
    ):
        parser = commands.add_parser(name, help=summary)
        parser.add_argument("--json", action="store_true", help=_JSON_HELP)
        parser.set_defaults(
            handler={"login": _login, "status": _status, "logout": _logout}[name]
        )
        if name == "logout":
            parser.add_argument(
                "-y", "--yes", action="store_true", help="do not ask before deleting"
            )
    listing = commands.add_parser(
        "list", help="list the profiles and the accounts they share"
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
    accounts = configurator.accounts()
    rows = [
        {
            "name": name,
            "signed_in": saved,
            "current": name == current,
            "account": accounts.get(name),
            "same_as": same_account(name, accounts),
        }
        for name, saved in found
    ]
    lines = [
        f"{'*' if row['current'] else ' '} {row['name']}"
        f"{'' if row['signed_in'] else '  (not signed in)'}"
        + (f"  (same account as {', '.join(row['same_as'])})" if row["same_as"] else "")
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
    existing = [found for found, _ in configurator.profiles()]
    if choose_profile(name, existing) not in existing:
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
    await _remember_account(deps)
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


async def _remember_account(deps: Deps) -> None:
    """Save which account signed in and warn if another profile holds it.

    Never fails the sign-in, which is already saved.
    """
    fingerprint = None
    if deps.conversations is not None and deps.transport != Transport.BROWSER.value:
        try:
            rows = await deps.conversations.list_conversations(1)
            main = rows[0] if rows and rows[0].primary else None
            if main is not None and main.summary.id is not None:
                fingerprint = account_fingerprint(main.summary.id.value)
        except Exception as exc:  # noqa: BLE001 - only the duplicate check is lost
            # The kind only: a detail could carry what a problem message must not.
            kind = type(exc).__name__
            if isinstance(exc, MuseProblem):
                kind = exc.problem.type.rsplit("#", 1)[-1]
            print(
                f"warning: the account could not be read ({kind}); "
                "duplicate profiles were not checked, and the spend limits count the runs of "
                "every profile until `musectl auth login` reads the account",
                file=sys.stderr,
            )
    try:
        configurator.save_account(deps.profile, fingerprint)
    except OSError:
        print(
            "warning: the account could not be saved; duplicate profiles were not checked",
            file=sys.stderr,
        )
    if others := same_account(deps.profile, configurator.accounts()):
        print(
            f"warning: same Muse account as profile {', '.join(others)}; "
            "a second account needs a separate Meta account (OKF-010)",
            file=sys.stderr,
        )


def _confirm(args: argparse.Namespace, name: str) -> None:
    """Refuse unless ``--yes`` was given or a person at a terminal agrees."""
    if args.yes:
        return
    if args.json or not sys.stdin.isatty():
        raise invalid_input.not_sent(
            f"auth logout deletes profile {name}, its history and cache; confirm with --yes"
        )
    print(
        f"Delete profile {name}, with its session, history and cache? [y/N] ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    if sys.stdin.readline().strip().lower() not in {"y", "yes"}:
        raise invalid_input.not_sent("not confirmed; nothing was removed")


def _forget_choice(name: str) -> None:
    """Drop a stored ``MUSECTL_PROFILE`` that names the removed profile."""
    store = configurator.config_store()
    if store.home_value("MUSECTL_PROFILE") == name:
        try:
            store.unset_value("MUSECTL_PROFILE", local=False)
        except MuseProblem as exc:  # the profile is already gone
            print(f"warning: {exc.problem.detail}", file=sys.stderr)
    if configurator.resolve_setting("MUSECTL_PROFILE") == name:
        print(
            f"warning: MUSECTL_PROFILE still names {name}; unset it in your "
            "environment, ./.env or --env-file",
            file=sys.stderr,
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
    _confirm(args, deps.profile)
    # A running generation holds the lock: it keeps its session and history.
    existed = deps.profile in configurator.accounts()
    with (deps.removal_lock or deps.lock)() if existed else nullcontext():
        removed = await deps.gateway.logout()
        if deps.cache is not None:
            deps.cache().purge()
    if deps.remove_profile is not None:
        deps.remove_profile()
    _forget_choice(deps.profile)
    return Result(
        {"status": "ok", "profile": deps.profile, "removed": removed},
        f"Local Muse session {'removed' if removed else 'not found'}; "
        + (
            f"profile {deps.profile} is deleted."
            if existed
            else f"there is no profile folder for {deps.profile}."
        )
        + " The Muse session itself is not revoked.",
    )
