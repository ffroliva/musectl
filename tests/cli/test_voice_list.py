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


def test_a_list_that_cannot_be_saved_is_still_printed(capsys) -> None:
    import json

    from musectl.domain.voice import Voice

    class Port:
        async def voices(self):
            return (Voice("avocado_v2:a", "Aria", "Feminine", "", "", ""),)

    class Full:
        def load(self):
            return None

        def save(self, catalog) -> bool:
            return False

    ports = {"voices": Port(), "voice_store": lambda: Full()}
    assert run(["voice", "list"], lambda: deps(**ports)) == 0
    assert "could not be saved" in capsys.readouterr().out
    assert run(["voice", "list", "--json"], lambda: deps(**ports)) == 0
    assert json.loads(capsys.readouterr().out)["saved"] is False
