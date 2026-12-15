"""The Voices page: each command on its own row, and a play button where a sample exists."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
PAGE = (DOCS / "VOICES.md").read_text(encoding="utf-8")

SOURCE = """\
| Alias | Style | Command |
|---|---|---|
| Aria | Warm | `musectl voice tts "Hi <you>." --voice Aria --out-file hello.mp3` |
| Helio | Gentle | `musectl voice tts "Ho." --voice Helio --out-file again.mp3` |

```sh
musectl voice tts --text-file a.txt --speaker "A=Aria" --out-file talk.mp3
```
"""


def _hooks() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "site_hooks", ROOT / "website" / "hooks.py"
    )
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _render(markdown: str, docs: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    hooks = _hooks()
    monkeypatch.setattr(hooks, "DOCS", docs)
    page = SimpleNamespace(file=SimpleNamespace(src_uri="VOICES.md"), meta={})
    return hooks.on_page_markdown(markdown, page)


def test_command_moves_to_a_second_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    html = _render(SOURCE, tmp_path, monkeypatch)
    assert "Command" not in html
    assert html.count('<tr class="nb-voice-cmd">') == 2
    assert '<td colspan="2">' in html
    assert "Hi &lt;you&gt;." in html
    assert "nb-play" not in html  # no sample files, so no buttons


def test_only_voices_with_a_sample_get_a_button(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    samples = tmp_path / "assets" / "voices"
    samples.mkdir(parents=True)
    for name in ("hello.mp3", "talk.mp3"):
        (samples / name).write_bytes(b"ID3")
    html = _render(SOURCE, tmp_path, monkeypatch)
    assert re.findall(r'data-src="([^"]+)"', html) == [
        "../assets/voices/hello.mp3",
        "../assets/voices/talk.mp3",
    ]
    assert 'aria-label="Play the Aria sample"' in html


def test_every_shipped_sample_belongs_to_a_command_on_the_page() -> None:
    samples = sorted(path.name for path in (DOCS / "assets" / "voices").glob("*.mp3"))
    assert samples
    home = {name for name, _lines in _hooks().TASTERS}
    assert [n for n in samples if f"--out-file {n}" not in PAGE and n not in home] == []


def test_home_taster_prefers_the_recorded_introduction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hooks = _hooks()
    monkeypatch.setattr(hooks, "DOCS", tmp_path)
    page = SimpleNamespace(file=SimpleNamespace(src_uri="INDEX.md"), meta={})
    hooks.on_page_markdown("", page)
    assert page.meta["voice_clip"] is None  # no clip, so no button

    samples = tmp_path / "assets" / "voices"
    samples.mkdir(parents=True)
    for name, expected in (("boat.mp3", "Marcus"), ("intro.mp3", "Woman")):
        (samples / name).write_bytes(b"ID3")
        hooks.on_page_markdown("", page)
        assert page.meta["voice_clip"]["src"] == f"assets/voices/{name}"
        assert page.meta["voice_clip"]["lines"][0][0] == expected


def test_the_site_loads_the_player() -> None:
    config = (ROOT / "website" / "mkdocs.yml").read_text(encoding="utf-8")
    assert "- javascripts/play.js" in config
