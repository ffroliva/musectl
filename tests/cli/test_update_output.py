"""What ``musectl update`` prints."""

from __future__ import annotations

import json

import pytest

from musectl import updates
from musectl.cli import Deps, run

FREE = 'uv tool install "musectl@latest"'


@pytest.mark.parametrize(
    ("done", "text"),
    [
        (updates.Updated("0.5.0", "0.5.1", FREE), "Updated musectl 0.5.0 to 0.5.1"),
        (
            updates.Updated("0.5.1", "0.5.1"),
            "musectl 0.5.1 is the newest version that uv installs here",
        ),
        (
            updates.Updated("0.5.0", "0.5.0", FREE),
            (
                "musectl 0.5.0 is the newest version that this copy allows: it was "
                f"installed with a version limit. For the newest stable release run `{FREE}`, "
                "then `musectl update`"
            ),
        ),
    ],
)
def test_the_result_names_the_way_out_of_a_pin(
    done: updates.Updated,
    text: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def no_deps() -> Deps:
        raise AssertionError("update needs no gateway")

    monkeypatch.setattr(updates, "update", lambda: done)

    assert run(["update"], no_deps) == 0
    assert capsys.readouterr().out.strip() == text
    assert run(["update", "--json"], no_deps) == 0
    assert json.loads(capsys.readouterr().out)["unpin"] == done.unpin
