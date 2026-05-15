"""Voice Activity Detection via Silero VAD (MIT).

Single responsibility: given a stream of 512-sample int16 chunks at
16 kHz, signal when speech started or ended. Silero VAD requires exactly
512 samples per frame at this sample rate; mismatched frames yield
`VadEvent.NONE` (no event), never an exception, so the real-time path
stays smooth.
"""
from __future__ import annotations

import enum

import numpy as np
from silero_vad import VADIterator, load_silero_vad

SAMPLE_RATE = 16_000
REQUIRED_CHUNK_SAMPLES = 512  # must match audio_io.CHUNK_SIZE


class VadEvent(enum.Enum):
    """What the VAD detected on the most recent frame."""

    NONE = "none"
    SPEECH_STARTED = "started"
    SPEECH_ENDED = "ended"


class SileroVad:
    """Streaming start/end-of-speech detector."""

    def __init__(self, min_silence_ms: int = 400, threshold: float = 0.5) -> None:
        self._model = load_silero_vad()
        self._iterator = VADIterator(
            self._model,
            threshold=threshold,
            sampling_rate=SAMPLE_RATE,
            min_silence_duration_ms=min_silence_ms,
        )

    def process(self, frame: bytes) -> VadEvent:
        """Feed one 512-sample int16 chunk; return what changed (if anything)."""
        samples = np.frombuffer(frame, dtype=np.int16)
        if len(samples) != REQUIRED_CHUNK_SAMPLES:
            return VadEvent.NONE
        normalized = samples.astype(np.float32) / 32768.0
        event = self._iterator(normalized, return_seconds=True)
        if not event:
            return VadEvent.NONE
        if "start" in event:
            return VadEvent.SPEECH_STARTED
        if "end" in event:
            return VadEvent.SPEECH_ENDED
        return VadEvent.NONE

    def reset(self) -> None:
        """Clear the iterator's internal probability state between utterances."""
        self._iterator.reset_states()
