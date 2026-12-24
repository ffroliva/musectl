"""The configurator is the only module outside ``adapters`` that imports an adapter."""

from __future__ import annotations

import ast
from pathlib import Path

import musectl
from musectl import configurator
from musectl.adapters.history_sqlite import SqliteHistory
from musectl.adapters.sqlite.conversations import CacheStore
from musectl.adapters.voice_store import JsonCustomVoiceStore, JsonVoiceStore

PACKAGE = Path(musectl.__file__).parent


def _imports_adapters(path: Path) -> list[int]:
    """Lines of ``path`` that import ``musectl.adapters``, relative imports included."""
    module = ".".join(path.relative_to(PACKAGE.parent).with_suffix("").parts)
    package = module.rsplit(".", 1)[0]  # "musectl.cli.__init__" -> "musectl.cli"
    lines = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package.rsplit(".", node.level - 1)[0]
                base = f"{parent}.{base}" if base else parent
            names = [base, *(f"{base}.{alias.name}" for alias in node.names)]
        else:
            continue
        if any(
            n == "musectl.adapters" or n.startswith("musectl.adapters.") for n in names
        ):
            lines.append(node.lineno)
    return lines


def test_only_the_configurator_imports_adapters():
    outside = [
        path
        for path in PACKAGE.rglob("*.py")
        if path.relative_to(PACKAGE).parts[0] != "adapters"
        and path.name != "configurator.py"
    ]
    found = {
        str(path.relative_to(PACKAGE)): lines
        for path in outside
        if (lines := _imports_adapters(path))
    }

    assert outside
    assert found == {}


def test_the_guard_sees_absolute_relative_and_type_only_imports(tmp_path, monkeypatch):
    sample = PACKAGE / "cli" / "sample.py"
    cases = {
        "import musectl.adapters.output\n": [1],
        "from musectl.adapters import config_store\n": [1],
        "from ..adapters.output import FileOutput\n": [1],
        "from .. import adapters\n": [1],
        "if TYPE_CHECKING:\n    from musectl.adapters.lock import FileLock\n": [2],
        "from musectl.application import ports\nfrom . import advice\n": [],
    }
    for source, expected in cases.items():
        monkeypatch.setattr(Path, "read_text", lambda self, encoding=None, s=source: s)
        assert _imports_adapters(sample) == expected, source


def test_the_guard_sees_relative_imports_in_a_package_init(monkeypatch):
    sources = {
        PACKAGE / "cli" / "__init__.py": "from ..adapters.output import FileOutput\n",
        PACKAGE / "__init__.py": "from . import adapters\n",
    }
    for path, source in sources.items():
        monkeypatch.setattr(Path, "read_text", lambda self, encoding=None, s=source: s)
        assert _imports_adapters(path) == [1], path


def test_default_deps_keep_the_home_they_were_built_with(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "first"))
    deps = configurator.default_deps()
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path / "second"))

    assert deps.cache is not None
    store = deps.cache()
    assert isinstance(store, CacheStore)
    assert store.path == tmp_path / "first" / "profile_default" / "cache.db"


def test_each_profile_has_its_own_session_history_and_cache(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    (tmp_path / "profile_denon82").mkdir()
    configurator.use_profile("denon82")
    deps = configurator.default_deps()
    assert deps.profile == "denon82"
    assert deps.cache is not None
    cache = deps.cache()
    assert isinstance(cache, CacheStore)
    assert cache.path == tmp_path / "profile_denon82" / "cache.db"
    history = configurator.history()
    assert isinstance(history, SqliteHistory)
    assert history.path == tmp_path / "profile_denon82" / "history.db"
    assert configurator.profile_home() == tmp_path / "profile_denon82"


def test_the_voice_catalog_is_shared_by_every_profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    (tmp_path / "profile_denon82").mkdir()
    configurator.use_profile("denon82")
    deps = configurator.default_deps()
    assert deps.voice_store is not None
    store = deps.voice_store()
    assert isinstance(store, JsonVoiceStore)
    assert store.path == tmp_path / "voices.json"


def test_the_profile_setting_chooses_when_no_flag_does(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    (tmp_path / "profile_work").mkdir()
    (tmp_path / "profile_denon82").mkdir()
    monkeypatch.setenv("MUSECTL_PROFILE", "work")
    assert configurator.profile() == "work"
    configurator.use_profile("denon82")
    assert configurator.profile() == "denon82"


def test_a_single_account_home_is_moved_into_the_default_profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    (tmp_path / "session.json").write_text("{}")
    assert configurator.profile_home() == tmp_path / "profile_default"
    assert (tmp_path / "profile_default" / "session.json").is_file()


def test_a_new_home_is_private_before_its_first_profile_is_made(tmp_path, monkeypatch):
    import os

    from musectl.adapters.session_store import SessionStore

    tightened = []
    real = os.chmod
    monkeypatch.setattr(
        os, "chmod", lambda p, m: (tightened.append((Path(p), m)), real(p, m))
    )
    home = tmp_path / "home"
    SessionStore(home / "profile_work", root=home).save({"cookies": [], "origins": []})
    assert tightened[:2] == [(home, 0o700), (home / "profile_work", 0o700)]


def test_custom_voices_are_shared_by_every_profile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MUSECTL_HOME", str(tmp_path))
    (tmp_path / "profile_denon82").mkdir()
    configurator.use_profile("denon82")
    deps = configurator.default_deps()
    assert deps.custom_voices is not None
    store = deps.custom_voices()
    assert isinstance(store, JsonCustomVoiceStore)
    assert store.path == tmp_path / "custom-voices.json"
