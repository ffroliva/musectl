from contextlib import nullcontext

from musectl.adapters.voice_store import JsonVoiceStore
from musectl.cli import Deps, run
from tests.conftest import FakeGateway
from tests.memory_history import MemoryHistory


def deps(**ports) -> Deps:
    return Deps(FakeGateway(), nullcontext, MemoryHistory(), **ports)


def test_without_a_local_store_it_is_refused(capsys) -> None:
    assert run(["voice", "list", "--json"], lambda: deps()) == 2
    assert "not available" in capsys.readouterr().out


def test_without_a_noise_port_reading_muse_is_refused(tmp_path, capsys) -> None:
    store = JsonVoiceStore(tmp_path / "voices.json")
    assert (
        run(["voice", "list", "--json"], lambda: deps(voice_store=lambda: store)) == 2
    )
    assert "Noise transport" in capsys.readouterr().out
    assert store.load() is None
