"""TTS lifecycle and follow-up arming.

Single responsibility: manage one optional `PiperSpeaker`. Spawns a
synthesis daemon thread per `speak(text)` call, emits `speaking_start`
before and `speaking_end` after, arms the `FollowupWindow` when
playback finishes (success OR failure), accepts `interrupt()` from
any thread, and `drain()`s a live speak thread on shutdown so the
final `speaking_end` event isn't dropped to daemon-thread death at
process exit. Absorbs the case where TTS is unavailable
(`speaker=None`) so callers don't need their own None-check.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from audio.tts import PiperSpeaker
from ipc.events import emit
from state.followup_window import FollowupWindow


class SpeakerController:
    SHUTDOWN_TTS_JOIN_TIMEOUT_S = 2.0

    def __init__(
        self,
        speaker: PiperSpeaker | None,
        followup: FollowupWindow,
        emitter: Callable[..., None] = emit,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._speaker = speaker
        self._followup = followup
        self._emit = emitter
        self._clock = clock
        self._thread: threading.Thread | None = None

    @property
    def description(self) -> str:
        return self._speaker.description if self._speaker else "unavailable"

    def speak(self, text: str) -> None:
        """Synthesize + play `text` in a daemon thread. Emits
        `speaking_start` before and `speaking_end` after, then arms
        the follow-up window. Silently emits an `error` event if TTS
        is unavailable; the caller doesn't need to check for None."""
        if self._speaker is None:
            self._emit("error", phase="speak", message="tts not loaded", recoverable=True)
            return

        speaker = self._speaker
        followup = self._followup
        emitter = self._emit

        def run() -> None:
            emitter("speaking_start")
            try:
                aborted = speaker.speak(text)
            except Exception as exc:  # noqa: BLE001
                emitter("error", phase="tts", message=str(exc), recoverable=True)
                emitter("speaking_end", aborted=True)
                followup.arm()
                return
            emitter("speaking_end", aborted=aborted)
            followup.arm()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self._thread = thread

    def interrupt(self) -> None:
        """Stop the in-flight `speak()` call. Safe to call from any
        thread. No-op if TTS is unavailable or nothing is speaking."""
        if self._speaker is not None:
            self._speaker.interrupt()

    def drain(self, timeout: float = SHUTDOWN_TTS_JOIN_TIMEOUT_S) -> None:
        """Give a live speak thread a brief window to emit
        `speaking_end` cleanly before the process exits. Without this,
        daemon-thread death at process exit drops the final event."""
        thread = self._thread
        if thread is None or not thread.is_alive():
            return
        self.interrupt()
        thread.join(timeout=timeout)
