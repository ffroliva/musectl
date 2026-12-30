"""The configurator: the one module that builds adapters and hands them to the core.

``cli`` and ``mcp`` never import ``musectl.adapters``; they take every adapter from
here, either through :class:`Deps` or through the functions below. Each function
imports its adapter when it is called, so parsing a command and ``docs`` load no
browser or session adapter.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from musectl.account import AccountPort, AccountReader
from musectl.application.ports import (
    ChatDeletePort,
    ConversationPort,
    CustomVoiceStorePort,
    FeedPort,
    FolderPort,
    History,
    LibraryPort,
    LocalCache,
    Lock,
    MediaGeneratorPort,
    MuseGateway,
    Output,
    SessionPort,
    TimingsStore,
    VoicePort,
    VoiceStorePort,
    WordAligner,
)
from musectl.domain.problem import invalid_input, not_logged_in

if TYPE_CHECKING:
    from musectl.adapters.noise.pacer import Pacer
    from musectl.adapters.sqlite.conversations import CacheStore
    from musectl.adapters.telemetry_sqlite import SqliteTelemetry
    from musectl.domain.telemetry import TelemetryEvent


@dataclass(frozen=True)
class Deps:
    gateway: MuseGateway
    lock: Callable[[], Lock]
    history: History
    # The Noise-transport ports; ``None`` where that transport is not wired in.
    conversations: ConversationPort | None = None
    session: SessionPort | None = None
    generator: MediaGeneratorPort | None = None  # text to speech, image or video
    cache: Callable[[], LocalCache] | None = None
    transport: str = "auto"
    transport_flag: str | None = (
        None  # only what --transport carried on the command line
    )
    feed: FeedPort | None = None
    library: LibraryPort | None = None
    folder: Callable[[Path, bool], FolderPort] | None = None
    # Paces every Noise request; the MCP server gives each tool call a new budget.
    pacer: Pacer | None = None
    voices: VoicePort | None = None
    voice_store: Callable[[], VoiceStorePort] | None = None
    custom_voices: Callable[[], CustomVoiceStorePort] | None = None
    profile: str = "default"  # the profile these adapters were built for
    remove_profile: Callable[[], None] | None = None  # deletes the profile folder
    # The generation lock without the signed-in check, for `auth logout`.
    removal_lock: Callable[[], Lock] | None = None
    word_aligner: WordAligner | None = None
    account: AccountPort | None = None
    chat_delete: ChatDeletePort | None = None


def default_deps() -> Deps:
    from musectl.adapters.browser.gateway import PlaywrightGateway
    from musectl.adapters.noise.gateway import NoiseGateway
    from musectl.adapters.noise.generation import NoiseGenerator
    from musectl.adapters.noise.pacer import Pacer
    from musectl.adapters.output import FolderOutput
    from musectl.adapters.profiles import profile_dir
    from musectl.adapters.session_store import SessionStore

    name = profile()  # fixed once, so session, history and cache share one profile
    root = profile_dir(home(), name)
    store = SessionStore(root, root=home())
    pacer = Pacer()

    def removal_lock() -> AbstractContextManager[None]:
        return _generate_lock(root, store.lock_path)

    def lock() -> AbstractContextManager[None]:
        # Asked at call time: a long-running process must not bring a
        # logged-out profile back by writing its run into it.
        if not store.exists():
            raise not_logged_in.not_sent("no saved Muse session")
        return removal_lock()

    noise = NoiseGateway(store.cookie_header, pacer=pacer)
    return Deps(
        PlaywrightGateway(store),
        lock,
        history(root),
        conversations=noise,
        chat_delete=noise,
        feed=noise,
        library=noise,
        folder=lambda path, overwrite: FolderOutput(path, overwrite),
        session=noise,
        generator=NoiseGenerator(noise),
        cache=lambda: cache(root),
        pacer=pacer,
        voices=noise,
        voice_store=voice_store,  # one catalog for every profile
        custom_voices=custom_voice_store,  # shared by every profile too
        profile=name,
        remove_profile=lambda: store.remove_home(removal_lock),
        removal_lock=removal_lock,
        account=AccountReader(noise),
    )


@contextmanager
def _generate_lock(folder: Path, profile_lock: Path) -> Iterator[None]:
    """The profile's lock, and the account's once it is known, read at call time.

    Without a known account it takes the lock of every other profile instead: each
    may hold the same account, and holds its own lock while it generates.
    """
    from musectl.adapters.lock import FileLock
    from musectl.adapters.profiles import read_account

    with FileLock(profile_lock):
        account = read_account(folder)
        if account is None:
            with ExitStack() as held:
                for path in _may_share_account(folder).values():
                    # A profile signed out meanwhile has no folder and must not get one.
                    with suppress(FileNotFoundError):
                        held.enter_context(
                            FileLock(path / profile_lock.name, make_folder=False)
                        )
                yield
            return
        with FileLock(home() / "locks" / f"{account}.lock"):
            yield


def _may_share_account(folder: Path) -> dict[str, Path]:
    """The other profiles whose account is that of ``folder``, or may be.

    An account that is not known may be this one: count it rather than miss it.
    """
    from musectl.adapters.profiles import list_profiles, profile_dir, read_account

    account = read_account(folder)
    folders = {name: profile_dir(home(), name) for name in list_profiles(home())}
    return {
        name: path
        for name, path in folders.items()
        if path != folder and (account is None or read_account(path) in (None, account))
    }


def home() -> Path:
    """musectl's home folder: ``MUSECTL_HOME``, else ``~/.musectl``."""
    from musectl.adapters.session_store import default_home

    return default_home()


_chosen_profile: str | None = None  # what --profile carried on the command line
_may_create = False  # only `auth login` makes a new profile


def use_profile(name: str | None, *, create: bool = False) -> None:
    """Use the profile named by ``--profile``; ``None`` leaves the choice to the settings.

    With ``create``, a profile that does not exist yet may be named.
    """
    global _chosen_profile, _may_create
    _chosen_profile, _may_create = name, create


def profile() -> str:
    """The profile in use: ``--profile``, else ``MUSECTL_PROFILE``, else the only one, else ``default``."""
    from musectl.adapters.profiles import list_profiles, migrate_single_account
    from musectl.domain.profile import choose_profile

    root = home()
    migrate_single_account(root)
    existing = list_profiles(root)
    chosen = (
        _chosen_profile
        if _chosen_profile is not None
        else resolve_setting("MUSECTL_PROFILE") or None
    )
    name = choose_profile(chosen, existing)
    if chosen is not None and name not in existing and not _may_create:
        raise invalid_input.not_sent(
            f"there is no profile {name}; see `musectl auth list`, "
            f"or sign in with `musectl auth login --profile {name}`"
        )
    return name


def profiles() -> list[tuple[str, bool]]:
    """Each profile in the home and whether it holds a saved session."""
    from musectl.adapters.profiles import (
        list_profiles,
        migrate_single_account,
        signed_in,
    )

    root = home()
    migrate_single_account(root)
    return [(name, signed_in(root, name)) for name in list_profiles(root)]


def accounts() -> dict[str, str | None]:
    """The account fingerprint of each profile, ``None`` where none was saved."""
    from musectl.adapters.profiles import list_profiles, profile_dir, read_account

    root = home()
    return {n: read_account(profile_dir(root, n)) for n in list_profiles(root)}


def save_account(name: str, fingerprint: str | None) -> None:
    from musectl.adapters.profiles import profile_dir, write_account

    write_account(profile_dir(home(), name), fingerprint)


def profile_home() -> Path:
    """The folder of the profile in use, inside the home."""
    from musectl.adapters.profiles import profile_dir

    return profile_dir(home(), profile())


def history(root: Path | None = None) -> History:
    from musectl.adapters.history_sqlite import AccountHistory, history_policy
    from musectl.adapters.lock import FileLock
    from musectl.adapters.session_store import SessionStore

    folder = root or profile_home()
    lock_path = SessionStore(folder, root=home()).lock_path

    def others() -> dict[str, Path]:
        return {n: p / "history.db" for n, p in _may_share_account(folder).items()}

    return AccountHistory(
        folder / "history.db", history_policy(), lambda: FileLock(lock_path), others
    )


def cache(root: Path | None = None) -> CacheStore:
    from musectl.adapters.history_sqlite import history_policy
    from musectl.adapters.sqlite.conversations import CacheStore

    return CacheStore((root or profile_home()) / "cache.db", history_policy())


def voice_store(root: Path | None = None) -> VoiceStorePort:
    from musectl.adapters.voice_store import JsonVoiceStore

    return JsonVoiceStore((root or home()) / "voices.json")


def custom_voice_store() -> CustomVoiceStorePort:
    from musectl.adapters.voice_store import JsonCustomVoiceStore

    return JsonCustomVoiceStore(home() / "custom-voices.json")


def file_output(
    out_file: Path | None, out_dir: Path | None, stem: str, suffix: str
) -> Output:
    from musectl.adapters.output import FileOutput

    return FileOutput(out_file, out_dir, stem, suffix)


def word_aligner() -> WordAligner:
    from musectl.adapters.word_aligner import FasterWhisperAligner

    return FasterWhisperAligner(home() / "timings-model")


def timings_store() -> TimingsStore:
    from musectl.adapters.output import SidecarFiles

    return SidecarFiles()


def timings_model_to_download() -> tuple[Path, int, str]:
    """The model folder, the bytes still to fetch and where they come from."""
    from musectl.adapters import timings_model

    target = home() / "timings-model"
    source = (
        f"huggingface.co/{timings_model.REPOSITORY} "
        f"at revision {timings_model.REVISION[:12]}"
    )
    return target, timings_model.bytes_to_download(target), source


def install_timings_model() -> Path:
    from musectl.adapters.timings_model import install

    target = home() / "timings-model"
    install(target)
    return target


def docs_pages() -> dict[str, str]:
    from musectl.adapters.docs_pages import read_pages

    return read_pages()


def config_store():  # unannotated: pyright infers the module and checks each call
    """The settings kept in ``.env`` files: read, set and unset."""
    from musectl.adapters import config_store

    return config_store


def resolve_setting(key: str) -> str | None:
    """A setting from the environment or a loaded ``.env``; ``None`` if unset."""
    from musectl.adapters.config_store import resolve

    return resolve(key)


def load_settings(env_file: str | None, *, check: bool) -> None:
    """Load the ``.env`` files; with ``check``, refuse a stored value that is invalid."""
    from musectl.adapters import dotenv_file

    dotenv_file.use(env_file)
    if check:
        from musectl.adapters.config_store import check_stored

        check_stored()


def read_local_settings() -> None:
    """Read the local ``.env``; a bad or missing file exits 2."""
    from musectl.adapters.dotenv_file import read_local

    read_local()


def trace_wire(sink: Callable[[str], None] | None) -> None:
    """Send each Noise frame summary to ``sink``; ``None`` stops tracing."""
    from musectl.adapters.noise import wire_trace

    wire_trace.use(sink)


def telemetry() -> SqliteTelemetry:
    from musectl.adapters.telemetry_sqlite import SqliteTelemetry

    return SqliteTelemetry(home())


def telemetry_upload():  # unannotated: pyright infers the module and checks each call
    """Upload consent and the weekly report."""
    from musectl.adapters import telemetry_upload

    return telemetry_upload


def record_telemetry(event: TelemetryEvent, *, after_command: bool) -> None:
    """Count one command; ``after_command`` also lets a due upload run."""
    from musectl.adapters import telemetry_upload
    from musectl.adapters.telemetry_sqlite import record_telemetry

    record_telemetry(event)
    if after_command:
        telemetry_upload.after_command()
