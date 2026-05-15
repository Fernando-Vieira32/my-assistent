"""Wake-word detection.

Single responsibility: given a frame of int16 mono 16 kHz audio bytes,
return a wake-word score in [0, 1]. The abstract interface keeps the
door open for a future custom-trained model without changing the rest
of the worker.

Default engine: openWakeWord (Apache-2.0) using its pretrained
`hey_jarvis` model. Fully offline at runtime; the model file is
downloaded once via `openwakeword.utils.download_models()` and cached
in the user config dir.
"""
from __future__ import annotations

import abc

import numpy as np
import openwakeword
from openwakeword.model import Model


class WakeWordEngine(abc.ABC):
    """Wake-word engine interface — score one int16 byte frame."""

    @abc.abstractmethod
    def predict(self, frame: bytes) -> float:
        """Return wake-word probability in [0, 1] for the given chunk."""

    @property
    @abc.abstractmethod
    def model_name(self) -> str:
        """Identifier of the loaded model, used in the `ready` event."""

    @property
    @abc.abstractmethod
    def threshold(self) -> float:
        """Score above which `predict` is considered a positive detection."""

    @abc.abstractmethod
    def reset(self) -> None:
        """Clear the engine's internal state between turns."""


class OpenWakeWordEngine(WakeWordEngine):
    DEFAULT_MODEL = "hey_jarvis"
    DEFAULT_THRESHOLD = 0.5

    def __init__(self, model_name: str = DEFAULT_MODEL, threshold: float = DEFAULT_THRESHOLD) -> None:
        openwakeword.utils.download_models([model_name])
        self._model = Model(wakeword_models=[model_name], inference_framework="onnx")
        self._model_name = model_name
        self._threshold = threshold

    def predict(self, frame: bytes) -> float:
        samples = np.frombuffer(frame, dtype=np.int16)
        scores = self._model.predict(samples)
        return float(scores.get(self._model_name, 0.0))

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def threshold(self) -> float:
        return self._threshold

    def reset(self) -> None:
        """Clear the model's internal prediction buffer (call on IDLE entry
        so stale audio doesn't re-fire the next wake."""
        self._model.reset()
