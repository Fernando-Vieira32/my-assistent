"""Audio I/O via sounddevice.

Single responsibility: continuously read 16 kHz mono int16 frames from the
default input device and push them as raw bytes into a bounded queue,
plus play short non-speech audio cues (e.g. "I'm listening" chime).
The PortAudio capture callback runs on a real-time thread, so it never
blocks — if the consumer falls behind, frames are dropped.

Constants here are the canonical source of truth for the wake-word and
VAD chunk size; both downstream modules consume 512-sample frames.
"""
from __future__ import annotations

import queue
from typing import Any

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16_000
CHUNK_SIZE = 512  # 32 ms at 16 kHz — required by Silero VAD
DTYPE = "int16"
CHANNELS = 1

CUE_SAMPLE_RATE = 22_050
WAKE_CUE_LOW_HZ = 660
WAKE_CUE_HIGH_HZ = 880
WAKE_CUE_TONE_S = 0.1  # each tone is 100 ms; total chime is ~200 ms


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


def play_wake_cue(volume: float = 0.3) -> None:
    """Play a short two-tone chime to signal that the wake word was heard.

    Plays asynchronously and silently no-ops if no audio output device is
    available. Total duration (~200 ms) is well under the wake pre-roll
    discard window in main.py, so the cue itself cannot leak into the
    captured utterance.
    """
    try:
        samples_per_tone = int(CUE_SAMPLE_RATE * WAKE_CUE_TONE_S)
        t = np.arange(samples_per_tone) / CUE_SAMPLE_RATE

        tone_low = volume * np.sin(2 * np.pi * WAKE_CUE_LOW_HZ * t)
        tone_high = volume * np.sin(2 * np.pi * WAKE_CUE_HIGH_HZ * t)

        # Fade in/out to avoid clicks at the edges.
        fade = max(1, int(samples_per_tone * 0.1))
        envelope = np.ones(samples_per_tone, dtype=np.float32)
        envelope[:fade] = np.linspace(0, 1, fade)
        envelope[-fade:] = np.linspace(1, 0, fade)

        cue = np.concatenate([tone_low * envelope, tone_high * envelope]).astype(np.float32)
        sd.play(cue, samplerate=CUE_SAMPLE_RATE, blocking=False)
    except Exception:
        # No speakers / audio backend issue — cue is non-essential, skip silently.
        pass
