"""Optional local faster-whisper adapter."""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType

from musectl.adapters import timings_model
from musectl.domain.problem import timings_unavailable

_REMEDY = (
    "word timings need the optional extra `musectl[timings]` and a model; "
    "run `musectl voice timings-model`"
)


class FasterWhisperAligner:
    def __init__(self, model_path: Path) -> None:
        self.model_path = model_path

    def check(self) -> None:
        self._library()

    def _library(self) -> ModuleType:
        """faster-whisper, once every model file is there at its pinned size."""
        if timings_model.incomplete(self.model_path):
            raise timings_unavailable.not_sent(_REMEDY)
        try:  # OSError: a native library that does not load
            return importlib.import_module("faster_whisper")
        except (ImportError, OSError) as exc:
            raise timings_unavailable.not_sent(
                f"{_REMEDY} ({type(exc).__name__} on import)"
            ) from None

    def align(self, audio: Path) -> tuple[int, str, list[tuple[str, float, float]]]:
        model = self._library().WhisperModel(
            str(self.model_path), local_files_only=True, device="cpu"
        )
        segments, info = model.transcribe(str(audio), word_timestamps=True)
        words = [
            (word.word, word.start, word.end)
            for segment in segments
            for word in (segment.words or [])
        ]
        return round(info.duration * 1000), info.language, words
