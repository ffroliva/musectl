"""Read, validate and change musectl's settings in the environment and the `.env` files.

Precedence: environment, then ``./.env``, then ``<home>/.env``, then the default. The working
folder may be someone else's, so ``./.env`` never sets the home and never loosens a limit that
``<home>/.env`` sets; a file the person names has no such restriction. It reads
every source itself, so an invalid stored value never stops the repair of that value.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

from musectl.adapters.dotenv_file import (
    is_explicit,
    local_path,
    read,
    read_local,
    write,
)
from musectl.adapters.session_store import default_home
from musectl.domain.problem import MuseProblem, invalid_input
from musectl.domain.settings import (
    SETTINGS,
    Entry,
    Origin,
    Setting,
    check_key,
    check_settable,
    check_value,
    invalid_reason,
    loosens,
    suggest,
)

_LOCAL = "./.env"
_HOME = "<home>/.env"
_FILE_ONLY_NOTE = "no effect from a file: environment-only"
_HOME_NOTE = "no effect from <home>/.env: the home is resolved before that file is read"
_FOLDER_NOTE = "no effect from ./.env: the working folder does not choose the home"
_OVERRULED_NOTE = (
    "the value in ./.env is ignored: that file cannot loosen a limit "
    "or change the profile that <home>/.env sets"
)
_PREFIX = "MUSECTL_"


@dataclass(frozen=True)
class _Source:
    origin: Origin
    path: Path | None
    data: dict[str, str]


def paths() -> tuple[Path, Path]:
    """``(<home>/.env, local file)``: the local file is ``./.env`` or the named env file."""
    return (default_home() / ".env").absolute(), local_path()


def _sources() -> list[_Source]:
    home_path, local_file = paths()
    local = read_local()  # first: it reports an unreadable file before the home is used
    # With the working directory as the home, the one file counts once, as ./.env.
    same = home_path.resolve() == local_file.resolve()
    return [
        _Source(
            "env", None, {k: v for k, v in os.environ.items() if k.startswith(_PREFIX)}
        ),
        _Source("env-file" if is_explicit() else _LOCAL, local_file, local),
        _Source(_HOME, home_path, {} if same else read(home_path)),
    ]


def _hit(setting: Setting, sources: list[_Source]) -> tuple[_Source, str] | None:
    """The source that sets ``setting`` and its value; an empty value counts as unset."""
    if setting.kind == "home":
        # <home>/.env cannot locate itself, so it never sets the home.
        sources = [s for s in sources if s.origin in ("env", "env-file")]
    for source in sources:
        if value := source.data.get(setting.key):
            if source.origin == _LOCAL and _folder_is_overruled(setting, sources):
                continue
            return source, value
    return None


def _folder_is_overruled(setting: Setting, sources: list[_Source]) -> bool:
    """Whether ``<home>/.env`` holds a limit or a profile that ``./.env`` may not replace."""
    _, local, home = sources
    mine, theirs = home.data.get(setting.key), local.data.get(setting.key)
    return (
        local.origin == _LOCAL
        and bool(mine and theirs)
        and loosens(setting, mine or "", theirs or "")
    )


def _home_line_in_the_folder(sources: list[_Source]) -> bool:
    """Whether ``./.env`` tries to set the home."""
    return sources[1].origin == _LOCAL and bool(sources[1].data.get("MUSECTL_HOME"))


def _in_a_file(setting: Setting, sources: list[_Source]) -> bool:
    return any(setting.key in s.data for s in sources[1:])


def _telemetry(setting: Setting, sources: list[_Source]) -> Entry:
    from musectl.adapters.telemetry_sqlite import telemetry_status

    note = _FILE_ONLY_NOTE if _in_a_file(setting, sources) else None
    status = telemetry_status(default_home())
    if status.enabled:
        return Entry(setting.key, None, "default", None, note, "on")
    if status.reason == "sentinel":
        sentinel = str(default_home() / "telemetry.off")
        return Entry(setting.key, "off", "telemetry", sentinel, note, "off")
    return Entry(setting.key, "off", "env", None, note, "off")


def _entry(setting: Setting, sources: list[_Source]) -> Entry:
    if setting.kind == "telemetry":
        return _telemetry(setting, sources)
    note = None
    if setting.kind == "env-only" and _in_a_file(setting, sources):
        note = _FILE_ONLY_NOTE
    if setting.kind == "home" and sources[2].data.get(setting.key):
        note = _HOME_NOTE
    if _folder_is_overruled(setting, sources):
        note = _OVERRULED_NOTE
    if setting.kind == "home" and _home_line_in_the_folder(sources):
        note = _FOLDER_NOTE
    hit = _hit(setting, sources)
    if setting.kind == "env-only":
        hit = (
            (sources[0], sources[0].data[setting.key])
            if setting.key in sources[0].data
            else None
        )
    if hit is None:
        default = str(default_home()) if setting.kind == "home" else setting.default
        return Entry(setting.key, None, "default", None, note, default)
    source, value = hit
    where = None if source.path is None else str(source.path)
    reason = invalid_reason(setting, value)
    if reason is not None:
        note = f"{value!r} is invalid, so other commands stop with exit 2: {reason}"
        return Entry(setting.key, value, source.origin, where, note, None)
    return Entry(setting.key, value, source.origin, where, note, value)


def entry(name: str) -> Entry:
    return _entry(check_key(name), _sources())


def entries(*, include_unset: bool) -> list[Entry]:
    """One entry per key; without ``include_unset`` only keys that are set or carry a note."""
    sources = _sources()
    found = [_entry(s, sources) for s in SETTINGS.values()]
    return [e for e in found if include_unset or e.origin != "default" or e.note]


def unknown_keys() -> list[tuple[str, str]]:
    """``(key, path)`` for each ``MUSECTL_*`` key in a file that is not a known key."""
    return [
        (key, str(source.path))
        for source in _sources()[1:]
        for key in source.data
        if key.startswith(_PREFIX) and key not in SETTINGS
    ]


def resolve(name: str) -> str | None:
    """The environment or file value of ``name``; ``None`` when neither sets it."""
    setting = check_key(name)
    hit = _hit(setting, _sources())
    return None if hit is None else hit[1]


def _shadows(setting: Setting, target: Path, *, removed: bool) -> list[str]:
    sources = _sources()
    if target == sources[1].path and _folder_is_overruled(setting, sources):
        return [f"{setting.key}: {_OVERRULED_NOTE}"]
    hit = _hit(setting, sources)
    if hit is None:
        return []
    source, _ = hit
    if source.path is not None and source.path.resolve() == target.resolve():
        return []
    if source.origin == "env":
        return [
            f"{setting.key} is set in the environment, which takes precedence over {target}"
        ]
    verb = "still sets" if removed else "takes precedence and sets"
    return [f"{source.path} {verb} {setting.key}"]


def _target(local: bool) -> Path:
    home_path, local_file = paths()
    return local_file if local else home_path


def check_target(name: str, *, local: bool) -> Setting:
    """The setting ``config set`` may write to the chosen file, or a refusal."""
    return check_settable(name, local=local and is_explicit())


def set_value(name: str, raw: str, *, local: bool) -> list[str]:
    """Write ``raw`` for ``name`` to ``./.env`` or ``<home>/.env``; return warnings."""
    setting = check_target(name, local=local)
    check_value(setting, raw)
    try:
        write(_target(local), setting.key, raw)
    except ValueError as exc:
        raise invalid_input(f"invalid value for {setting.key}: {exc}") from None
    return _shadows(setting, _target(local), removed=False)


def unset_value(name: str, *, local: bool) -> tuple[bool, list[str]]:
    """Remove ``name`` from the chosen file: whether it was there, and the sources that still set it."""
    setting = check_key(name)
    if setting.kind in ("telemetry", "env-only"):
        check_settable(name, local=local)
    removed = write(_target(local), setting.key, None)
    return removed, _shadows(setting, _target(local), removed=True)


def _settings(local: bool) -> dict[str, str]:
    return read_local() if local else read(_target(False))


def unset_unknown(name: str, *, local: bool) -> tuple[str, Path]:
    """Remove an unknown ``MUSECTL_*`` key from the chosen file: ``(key, path)``."""
    key = name.upper()
    target = _target(local)
    present = [
        k for k in _settings(local) if k.startswith(_PREFIX) and k not in SETTINGS
    ]
    if key in present:
        write(target, key, None)
        return key, target
    if key in _settings(not local):
        fix, where = ("drop --local", _HOME) if local else ("add --local", _LOCAL)
        raise invalid_input(f"{key} is in {where}, not in {target}: {fix}")
    hint = suggest(name)
    raise invalid_input(
        f"unknown key {key}" + (f"; did you mean {hint}?" if hint else "")
    )


def home_value(name: str) -> str | None:
    """What ``<home>/.env`` itself holds for ``name``, whatever takes precedence."""
    return _settings(False).get(check_key(name).key)


def check_stored() -> None:
    """Refuse to start when the value that applies to a setting is invalid."""
    sources = _sources()
    if _home_line_in_the_folder(sources) and not sources[0].data.get("MUSECTL_HOME"):
        # Going on with the usual home could use another account than the person expects.
        problem = invalid_input(f"MUSECTL_HOME in {sources[1].path}: {_FOLDER_NOTE}")
        fix = (
            "run musectl config unset MUSECTL_HOME --local; "
            "if you wrote that line yourself, set MUSECTL_HOME in the environment instead"
        )
        raise MuseProblem(replace(problem.problem, remediation=fix))
    for setting in SETTINGS.values():
        hit = _hit(setting, sources)
        if hit is None or setting.kind in ("env-only", "telemetry"):
            continue
        source, value = hit
        reason = invalid_reason(setting, value)
        if reason is None:
            continue
        where = "the environment" if source.path is None else str(source.path)
        problem = invalid_input(f"{setting.key}={value!r} in {where}: {reason}").problem
        raise MuseProblem(replace(problem, remediation=_repair(setting, source)))


def _repair(setting: Setting, source: _Source) -> str:
    if source.path is None:
        return f"unset {setting.key} in your shell environment"
    if source.origin == _HOME:
        flag = ""
    else:
        named = f" --env-file {source.path}" if source.origin == "env-file" else ""
        flag = f" --local{named}"
    return (
        f"musectl config set {setting.key} <value>{flag}, "
        f"or musectl config unset {setting.key}{flag}"
    )
