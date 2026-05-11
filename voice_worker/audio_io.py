"""Audio I/O via sounddevice.

Single responsibility: continuously read 16 kHz mono int16 frames from the
default input device and push them as raw bytes into a bounded queue.
The PortAudio callback runs on a real-time thread, so it never blocks —
if the consumer falls behind, frames are dropped.

Constants here are the canonical source of truth for the wake-word and
VAD chunk size; both downstream modules consume 512-sample frames.
"""
from __future__ import annotations

import queue
from typing import Any

import sounddevice as sd

SAMPLE_RATE = 16_000
CHUNK_SIZE = 512  # 32 ms at 16 kHz — required by Silero VAD
DTYPE = "int16"
CHANNELS = 1


class AudioInput:
    """Mic capture pushing fixed-size int16 byte chunks into a queue."""

    def __init__(self, audio_queue: "queue.Queue[bytes]", device: int | str | None = None) -> None:
        self._queue = audio_queue
        self._device = device
        self._stream: sd.RawInputStream | None = None

    def _callback(self, indata: bytes, _frames: int, _time: Any, _status: sd.CallbackFlags) -> None:
        # Real-time PortAudio thread — never block. Drop the frame if the
        # consumer is too slow rather than back-pressuring the audio driver.
        try:
            self._queue.put_nowait(bytes(indata))
        except queue.Full:
            pass

    def start(self) -> None:
        self._stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            blocksize=CHUNK_SIZE,
            dtype=DTYPE,
            channels=CHANNELS,
            device=self._device,
            callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
