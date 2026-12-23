"""The timings of saved audio: every failure names the file and leaves it there."""

from __future__ import annotations

from pathlib import Path

import pytest

from musectl.domain.problem import MuseProblem, timings_unavailable


class Aligner:
    def __init__(self, result: object) -> None:
        self.result = result

    def check(self) -> None:
        return None

    def align(self, audio: Path) -> tuple[int, str, list[tuple[str, float, float]]]:
        if isinstance(self.result, Exception):
            raise self.result
        return 1000, "en", [(str(self.result), 0.1, 0.4)]


class Store:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.written: dict[Path, bytes] = {}

    def check(self, sidecar: Path) -> None:
        return None

    def sha256(self, audio: Path) -> str:
        return "0" * 64

    def write(self, sidecar: Path, data: bytes) -> None:
        if self.error:
            raise self.error
        self.written[sidecar] = data


def test_the_sidecar_is_named_after_the_whole_audio_name() -> None:
    from musectl.application.timings import write_timings

    store = Store()
    target = write_timings(
        Aligner("hello"), store, Path("lights.mp3"), [("Hello.", None)]
    )
    assert target == Path("lights.mp3.words.json")
    assert list(store.written) == [target]


@pytest.mark.parametrize(
    ("aligner", "store", "slug"),
    [
        (Aligner(RuntimeError("secret")), Store(), "timings-failed"),
        (Aligner(OSError("secret")), Store(), "timings-failed"),
        (Aligner(timings_unavailable.not_sent("gone")), Store(), "timings-failed"),
        (Aligner("hello"), Store(PermissionError("secret")), "timings-failed"),
        (Aligner("noise"), Store(), "timings-unmatched"),
    ],
)
def test_a_failure_after_saving_names_the_audio(
    aligner: Aligner, store: Store, slug: str
) -> None:
    from musectl.application.timings import write_timings

    with pytest.raises(MuseProblem) as exc:
        write_timings(aligner, store, Path("lights.mp3"), [("Hello.", None)])
    problem = exc.value.problem
    assert problem.type.endswith(f"#{slug}")
    assert "lights.mp3" in problem.detail
    assert "secret" not in problem.detail
    assert problem.retryable is False
    assert type(exc.value) is MuseProblem  # not "nothing was sent"
