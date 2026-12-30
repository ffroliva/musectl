"""Direct generation must not start Playwright, even to check usage."""

from dataclasses import replace

import pytest

from musectl.adapters.browser.gateway import PlaywrightGateway
from musectl.adapters.session_store import SessionStore
from musectl.cli import run
from tests.cli import test_transport_refusal as transport

noise = transport.noise


@transport.every_kind
@pytest.mark.parametrize(("option", "code"), [("--cost", 2), ("--repeat", 47)])
def test_noise_never_starts_the_real_browser(
    deps, monkeypatch, noise, argv, media, option, code, tmp_path
):
    starts = []

    def start():
        starts.append("start")
        raise RuntimeError("the browser was started")

    monkeypatch.setattr("musectl.adapters.browser.navigation.async_playwright", start)
    transport.record_limit(deps.history)
    store = SessionStore(tmp_path / "profile")
    store.save({"cookies": []})
    deps = replace(
        deps, gateway=PlaywrightGateway(store), generator=transport.Direct(media)
    )
    argv = [*argv, option, "--out-dir", str(tmp_path)]
    assert run([*noise, *argv], deps) == code
    assert starts == []
    assert run(["--transport", "browser", *argv], deps) == 1  # the control
    assert starts != []
