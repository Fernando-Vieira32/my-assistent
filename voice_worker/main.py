"""Voice worker main loop — Phase 2 (input path).

State machine: IDLE → CAPTURING → IDLE. Listens to the microphone via
AudioInput, detects "hey jarvis" via OpenWakeWordEngine, captures the
following utterance bounded by SileroVad, transcribes via
WhisperTranscriber, and emits one `transcript` event per turn on stdout.

TTS arrives in Phase 3; full Ruby integration in Phase 4.

Run standalone (after `bin/setup-voice`):

    voice_worker/venv/bin/python -u voice_worker/main.py

Shut down via Ctrl-D (stdin EOF) or `{"action":"shutdown"}` on stdin.
"""
from __future__ import annotations

import queue
import sys
import threading
import time
from collections import deque
from enum import Enum
from typing import Any

from audio.audio_io import AudioInput
from audio.stt import WhisperTranscriber
from audio.tts import PiperSpeaker
from audio.vad import SileroVad, VadEvent
from audio.wake_word import OpenWakeWordEngine
from ipc.events import emit, log, parse_command
from state.followup_window import FollowupWindow
from state.speaker_controller import SpeakerController
from state.wake_cue_scheduler import WakeCueScheduler

CAPTURE_TIMEOUT_S = 15.0
AUDIO_QUEUE_MAX = 50
AUDIO_POLL_TIMEOUT_S = 0.1
# Drop audio after wake detection so the wake-word tail AND the cue
# itself never leak into the captured utterance. Sized to cover the cue
# delay (1.0 s, see WakeCueScheduler) + cue length (~0.2 s) + a small
# buffer.
WAKE_PRE_ROLL_DISCARD_S = 1.4
# After wake, if the user stays silent this long, abort the turn without
# calling STT. Prevents Whisper from hallucinating "hey jarvis" on the
# silence (a common failure mode after the wake-word primes the audio).
NO_SPEECH_AFTER_WAKE_TIMEOUT_S = 3.0
# Silero VAD takes ~100-300 ms to report SPEECH_STARTED after the user
# actually starts speaking, which clips the leading phonemes ("que" of
# "que horas são" becomes "e horas"). Keep a rolling deque of the most
# recent post-pre-roll chunks so we can prepend them once VAD fires —
# 12 chunks * 32 ms/chunk ≈ 384 ms of pre-speech context.
LOOKBACK_BUFFER_CHUNKS = 12


class State(Enum):
    IDLE = "idle"
    AWAITING_SPEECH = "awaiting_speech"     # post-wake, plays chime, discards wake-tail
    AWAITING_FOLLOWUP = "awaiting_followup" # post-TTS, no chime, no pre-roll discard
    RECORDING = "recording"


def _drain_stdin(cmd_q: "queue.Queue[dict[str, Any]]") -> None:
    """Daemon thread: forward stdin command lines into the queue, signal EOF."""
    for line in sys.stdin:
        cmd = parse_command(line)
        if cmd is not None:
            cmd_q.put(cmd)
    cmd_q.put({"action": "shutdown"})


def _load_modules() -> tuple[OpenWakeWordEngine, SileroVad, WhisperTranscriber, PiperSpeaker | None] | None:
    """Load wake/VAD/STT models, plus TTS if available. TTS failure is
    non-fatal — the worker still serves the input pipeline without it.
    Returns None if any of the mandatory modules fail."""
    try:
        log("loading models (first run may take a moment)")
        wake = OpenWakeWordEngine()
        vad = SileroVad()
        stt = WhisperTranscriber()
    except Exception as exc:  # noqa: BLE001 — surface any boot failure verbatim
        emit("error", phase="boot", message=str(exc), recoverable=False)
        return None

    try:
        speaker: PiperSpeaker | None = PiperSpeaker()
    except Exception as exc:  # noqa: BLE001
        emit("error", phase="tts_boot", message=str(exc), recoverable=True)
        log(f"tts unavailable: {exc}")
        speaker = None
    return wake, vad, stt, speaker


def _start_audio(audio_q: "queue.Queue[bytes]") -> AudioInput | None:
    audio = AudioInput(audio_q)
    try:
        audio.start()
    except Exception as exc:  # noqa: BLE001
        emit("error", phase="audio_init", message=str(exc), recoverable=False)
        return None
    return audio


def _process_commands(
    cmd_q: "queue.Queue[dict[str, Any]]",
    speaker_ctl: SpeakerController,
) -> bool:
    """Drain pending commands from the queue. Returns True if shutdown
    was requested. Speak/interrupt commands are dispatched to the
    `SpeakerController`, which handles the None-speaker case
    internally."""
    while True:
        try:
            cmd = cmd_q.get_nowait()
        except queue.Empty:
            return False

        action = cmd.get("action")
        if action == "shutdown":
            return True
        if action == "speak":
            text = (cmd.get("text") or "").strip()
            if text:
                speaker_ctl.speak(text)
        elif action == "interrupt":
            speaker_ctl.interrupt()


def _emit_transcript(stt_result: Any) -> None:
    payload: dict[str, Any] = {
        "text": stt_result.text,
        "no_speech_prob": round(stt_result.no_speech_prob, 3),
        "duration_s": round(stt_result.duration_s, 2),
    }
    if stt_result.filtered_reason:
        payload["filtered"] = stt_result.filtered_reason
    emit("transcript", **payload)


def main() -> int:
    loaded = _load_modules()
    if loaded is None:
        return 1
    wake, vad, stt, speaker = loaded

    audio_q: "queue.Queue[bytes]" = queue.Queue(maxsize=AUDIO_QUEUE_MAX)
    cmd_q: "queue.Queue[dict[str, Any]]" = queue.Queue()

    threading.Thread(target=_drain_stdin, args=(cmd_q,), daemon=True).start()

    audio = _start_audio(audio_q)
    if audio is None:
        return 1

    followup_window = FollowupWindow()
    cue_scheduler = WakeCueScheduler()
    speaker_ctl = SpeakerController(speaker=speaker, followup=followup_window)

    emit(
        "ready",
        stt=stt.description,
        tts=speaker_ctl.description,
        wake=f"openwakeword:{wake.model_name}",
    )

    state = State.IDLE
    capture_buffer = bytearray()
    lookback_buffer: deque[bytes] = deque(maxlen=LOOKBACK_BUFFER_CHUNKS)
    wake_at = 0.0
    speech_started_at = 0.0

    try:
        while True:
            if _process_commands(cmd_q, speaker_ctl):
                break

            try:
                chunk = audio_q.get(timeout=AUDIO_POLL_TIMEOUT_S)
            except queue.Empty:
                continue

            if state is State.IDLE:
                if followup_window.active():
                    log(f"opening follow-up window ({followup_window.window_s:.0f}s, no wake needed)")
                    state = State.AWAITING_FOLLOWUP
                    capture_buffer.clear()
                    lookback_buffer.clear()
                    vad.reset()
                    continue
                score = wake.predict(chunk)
                if score >= wake.threshold:
                    emit("wake", score=round(score, 3))
                    cue_scheduler.schedule()
                    state = State.AWAITING_SPEECH
                    capture_buffer.clear()
                    lookback_buffer.clear()
                    wake_at = time.monotonic()
                    followup_window.disarm()
                    vad.reset()
            elif state is State.AWAITING_SPEECH:
                elapsed_since_wake = time.monotonic() - wake_at
                if elapsed_since_wake < WAKE_PRE_ROLL_DISCARD_S:
                    # Drop the wake-word tail — neither VAD, buffer, nor
                    # lookback see it.
                    continue
                event = vad.process(chunk)
                if event is VadEvent.SPEECH_STARTED:
                    # Prepend the recent pre-speech chunks so VAD's detection
                    # latency doesn't clip the leading phonemes of the word.
                    capture_buffer.extend(b"".join(lookback_buffer))
                    lookback_buffer.clear()
                    capture_buffer.extend(chunk)
                    speech_started_at = time.monotonic()
                    state = State.RECORDING
                    followup_window.disarm()
                elif elapsed_since_wake > (WAKE_PRE_ROLL_DISCARD_S + NO_SPEECH_AFTER_WAKE_TIMEOUT_S):
                    log(f"discarding turn: no speech within {NO_SPEECH_AFTER_WAKE_TIMEOUT_S}s after wake")
                    state = State.IDLE
                    wake.reset()
                    lookback_buffer.clear()
                else:
                    lookback_buffer.append(chunk)
            elif state is State.AWAITING_FOLLOWUP:
                event = vad.process(chunk)
                if event is VadEvent.SPEECH_STARTED:
                    capture_buffer.extend(b"".join(lookback_buffer))
                    lookback_buffer.clear()
                    capture_buffer.extend(chunk)
                    speech_started_at = time.monotonic()
                    state = State.RECORDING
                    followup_window.disarm()
                elif followup_window.expired():
                    log("follow-up window expired; next turn needs wake word")
                    state = State.IDLE
                    followup_window.disarm()
                    lookback_buffer.clear()
                else:
                    lookback_buffer.append(chunk)
            else:  # State.RECORDING
                capture_buffer.extend(chunk)
                event = vad.process(chunk)
                speech_elapsed = time.monotonic() - speech_started_at
                if event is VadEvent.SPEECH_ENDED or speech_elapsed > CAPTURE_TIMEOUT_S:
                    result = stt.transcribe(bytes(capture_buffer))
                    _emit_transcript(result)
                    state = State.IDLE
                    capture_buffer.clear()
                    lookback_buffer.clear()
                    wake.reset()
    finally:
        speaker_ctl.drain()
        audio.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
