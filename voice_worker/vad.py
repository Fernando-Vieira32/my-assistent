"""Voice Activity Detection via Silero VAD (MIT).

Single responsibility: given a stream of 512-sample int16 chunks at
16 kHz, decide when speech has ended (trailing silence longer than
`min_silence_ms`). Silero VAD requires exactly 512 samples per frame at
this sample rate; mismatched frames are skipped to avoid raising in the
real-time path.
"""
from __future__ import annotations

import numpy as np
from silero_vad import VADIterator, load_silero_vad

SAMPLE_RATE = 16_000
REQUIRED_CHUNK_SAMPLES = 512  # must match audio_io.CHUNK_SIZE


class SileroVad:
    """Streaming end-of-speech detector."""

    def __init__(self, min_silence_ms: int = 400, threshold: float = 0.5) -> None:
        self._model = load_silero_vad()
        self._iterator = VADIterator(
            self._model,
            threshold=threshold,
            sampling_rate=SAMPLE_RATE,
            min_silence_duration_ms=min_silence_ms,
        )

    def process(self, frame: bytes) -> bool:
        """Feed one 512-sample int16 chunk. Returns True if speech just ended."""
        samples = np.frombuffer(frame, dtype=np.int16)
        if len(samples) != REQUIRED_CHUNK_SAMPLES:
            return False
        normalized = samples.astype(np.float32) / 32768.0
        event = self._iterator(normalized, return_seconds=True)
        return bool(event and "end" in event)

    def reset(self) -> None:
        """Clear the iterator's internal probability state between utterances."""
        self._iterator.reset_states()
