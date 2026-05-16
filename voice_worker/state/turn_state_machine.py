"""Per-chunk state machine for one voice turn.

Single responsibility: own the IDLE → AWAITING_SPEECH → RECORDING →
IDLE flow plus the IDLE → AWAITING_FOLLOWUP → RECORDING → IDLE
shortcut that lets the user talk again after TTS without saying the
wake word. One call to `tick(chunk)` processes one audio frame and
may emit `wake` or `transcript` events. State transitions route
through private `_enter_*()` helpers so a future 5th state only
needs its own helper instead of patching N existing branches.

Thread safety: `tick()` asserts it runs on the same thread that
constructed the machine. wake/vad/stt are not thread-safe (numpy +
ONNX backing) so this is a hard invariant — accidentally invoking
`tick()` from a Timer or signal handler would corrupt model state.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from enum import Enum
from typing import Any, Callable

from audio.stt import WhisperTranscriber
from audio.vad import SileroVad, VadEvent
from audio.wake_word import WakeWordEngine
from ipc.events import emit, log
from state.followup_window import FollowupWindow
from state.wake_cue_scheduler import WakeCueScheduler


class _State(Enum):
    IDLE = "idle"
    AWAITING_SPEECH = "awaiting_speech"
    AWAITING_FOLLOWUP = "awaiting_followup"
    RECORDING = "recording"


class TurnStateMachine:
    CAPTURE_TIMEOUT_S = 15.0
    WAKE_PRE_ROLL_DISCARD_S = 1.4
    NO_SPEECH_AFTER_WAKE_TIMEOUT_S = 3.0
    LOOKBACK_BUFFER_CHUNKS = 12

    def __init__(
        self,
        wake: WakeWordEngine,
        vad: SileroVad,
        stt: WhisperTranscriber,
        cue: WakeCueScheduler,
        followup: FollowupWindow,
        emitter: Callable[..., None] = emit,
        logger: Callable[[str], None] = log,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._wake = wake
        self._vad = vad
        self._stt = stt
        self._cue = cue
        self._followup = followup
        self._emit = emitter
        self._log = logger
        self._clock = clock
        self._owner_tid = threading.get_ident()

        self._state = _State.IDLE
        self._capture = bytearray()
        self._lookback: deque[bytes] = deque(maxlen=self.LOOKBACK_BUFFER_CHUNKS)
        self._wake_at = 0.0
        self._speech_started_at = 0.0

    def tick(self, chunk: bytes) -> None:
        """Process one audio chunk. Must be called from the same
        thread that constructed the machine."""
        assert threading.get_ident() == self._owner_tid, (
            "TurnStateMachine.tick() called from a different thread "
            "than construction; wake/vad/stt are not thread-safe."
        )

        if self._state is _State.IDLE:
            self._handle_idle(chunk)
        elif self._state is _State.AWAITING_SPEECH:
            self._handle_awaiting_speech(chunk)
        elif self._state is _State.AWAITING_FOLLOWUP:
            self._handle_awaiting_followup(chunk)
        else:  # RECORDING
            self._handle_recording(chunk)

    # --- state-transition helpers (centralized cleanup) ---

    def _enter_idle(self, reset_wake: bool = False) -> None:
        self._state = _State.IDLE
        self._capture.clear()
        self._lookback.clear()
        if reset_wake:
            self._wake.reset()

    def _enter_awaiting_speech(self) -> None:
        self._state = _State.AWAITING_SPEECH
        self._capture.clear()
        self._lookback.clear()
        self._wake_at = self._clock()
        self._followup.disarm()
        self._vad.reset()

    def _enter_awaiting_followup(self) -> None:
        self._state = _State.AWAITING_FOLLOWUP
        self._capture.clear()
        self._lookback.clear()
        self._vad.reset()

    def _enter_recording(self, first_chunk: bytes) -> None:
        # Prepend the lookback frames so VAD's detection latency
        # doesn't clip the leading phonemes of the user's word.
        self._capture.extend(b"".join(self._lookback))
        self._lookback.clear()
        self._capture.extend(first_chunk)
        self._state = _State.RECORDING
        self._speech_started_at = self._clock()
        self._followup.disarm()

    # --- per-state handlers ---

    def _handle_idle(self, chunk: bytes) -> None:
        if self._followup.active():
            self._log(f"opening follow-up window ({self._followup.window_s:.0f}s, no wake needed)")
            self._enter_awaiting_followup()
            return
        score = self._wake.predict(chunk)
        if score >= self._wake.threshold:
            self._emit("wake", score=round(score, 3))
            self._cue.schedule()
            self._enter_awaiting_speech()

    def _handle_awaiting_speech(self, chunk: bytes) -> None:
        elapsed = self._clock() - self._wake_at
        if elapsed < self.WAKE_PRE_ROLL_DISCARD_S:
            # Drop the wake-word tail — neither VAD nor lookback see it.
            return
        event = self._vad.process(chunk)
        if event is VadEvent.SPEECH_STARTED:
            self._enter_recording(chunk)
        elif elapsed > self.WAKE_PRE_ROLL_DISCARD_S + self.NO_SPEECH_AFTER_WAKE_TIMEOUT_S:
            self._log(f"discarding turn: no speech within {self.NO_SPEECH_AFTER_WAKE_TIMEOUT_S}s after wake")
            self._enter_idle(reset_wake=True)
        else:
            self._lookback.append(chunk)

    def _handle_awaiting_followup(self, chunk: bytes) -> None:
        event = self._vad.process(chunk)
        if event is VadEvent.SPEECH_STARTED:
            self._enter_recording(chunk)
        elif self._followup.expired():
            self._log("follow-up window expired; next turn needs wake word")
            self._followup.disarm()
            self._enter_idle()
        else:
            self._lookback.append(chunk)

    def _handle_recording(self, chunk: bytes) -> None:
        self._capture.extend(chunk)
        event = self._vad.process(chunk)
        speech_elapsed = self._clock() - self._speech_started_at
        if event is VadEvent.SPEECH_ENDED or speech_elapsed > self.CAPTURE_TIMEOUT_S:
            result = self._stt.transcribe(bytes(self._capture))
            self._emit_transcript(result)
            self._enter_idle(reset_wake=True)

    def _emit_transcript(self, result: Any) -> None:
        payload: dict[str, Any] = {
            "text": result.text,
            "no_speech_prob": round(result.no_speech_prob, 3),
            "duration_s": round(result.duration_s, 2),
        }
        if result.filtered_reason:
            payload["filtered"] = result.filtered_reason
        self._emit("transcript", **payload)
