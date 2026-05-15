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
from dataclasses import dataclass
from enum import Enum
from threading import Timer
from typing import Any

from audio.audio_io import AudioInput, play_wake_cue
from audio.stt import WhisperTranscriber
from audio.tts import PiperSpeaker
from audio.vad import SileroVad, VadEvent
from audio.wake_word import OpenWakeWordEngine
from ipc.events import emit, log, parse_command

CAPTURE_TIMEOUT_S = 15.0
AUDIO_QUEUE_MAX = 50
AUDIO_POLL_TIMEOUT_S = 0.1
# Wait this long after wake detection before playing the "I'm listening"
# chime. Wake typically fires mid-utterance, so a small delay lets the
# user finish saying "jarvis" before the cue plays over their voice.
WAKE_CUE_DELAY_S = 1.0
# Drop audio after wake detection so the wake-word tail AND the cue
# itself never leak into the captured utterance. Sized to cover the cue
# delay (1.0 s) + cue length (~0.2 s) + a small buffer.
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
# After Jarvis finishes speaking, keep listening for this long without
# requiring another wake word. Lets users have a natural multi-turn
# conversation. Silence past this window returns the worker to IDLE
# and the next turn must be summoned by saying "hey jarvis" again.
FOLLOWUP_WINDOW_S = 30.0


class State(Enum):
    IDLE = "idle"
    AWAITING_SPEECH = "awaiting_speech"     # post-wake, plays chime, discards wake-tail
    AWAITING_FOLLOWUP = "awaiting_followup" # post-TTS, no chime, no pre-roll discard
    RECORDING = "recording"


@dataclass
class WorkerState:
    """Operational state shared between the command processor and shutdown."""

    speak_thread: threading.Thread | None = None
    # Monotonic time after which the follow-up listening window expires.
    # Set when TTS finishes; cleared when a new utterance starts recording
    # or when an explicit wake word fires.
    followup_deadline: float = 0.0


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
    speaker: PiperSpeaker | None,
    state: WorkerState,
) -> bool:
    """Drain pending commands from the queue. Returns True if shutdown
    was requested. Speak/interrupt commands are dispatched to `speaker`
    (or rejected if TTS is unavailable). The active speak thread is
    tracked on `state` so shutdown can wait for it to emit speaking_end."""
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
            if not text:
                continue
            if speaker is None:
                emit("error", phase="speak", message="tts not loaded", recoverable=True)
                continue
            state.speak_thread = _start_speak(text, speaker, state)
        elif action == "interrupt":
            if speaker is not None:
                speaker.interrupt()


def _start_speak(text: str, speaker: PiperSpeaker, state: WorkerState) -> threading.Thread:
    """Launch a daemon thread that synthesizes + plays, emitting
    speaking_start before and speaking_end after. Opens a follow-up
    listening window in `state.followup_deadline` so the worker can
    continue the conversation without requiring another wake word.
    Returns the thread so the caller can join it on shutdown."""
    def run() -> None:
        emit("speaking_start")
        try:
            aborted = speaker.speak(text)
        except Exception as exc:  # noqa: BLE001
            emit("error", phase="tts", message=str(exc), recoverable=True)
            emit("speaking_end", aborted=True)
            state.followup_deadline = time.monotonic() + FOLLOWUP_WINDOW_S
            return
        emit("speaking_end", aborted=aborted)
        state.followup_deadline = time.monotonic() + FOLLOWUP_WINDOW_S

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


SHUTDOWN_TTS_JOIN_TIMEOUT_S = 2.0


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

    emit(
        "ready",
        stt=stt.description,
        tts=speaker.description if speaker else "unavailable",
        wake=f"openwakeword:{wake.model_name}",
    )

    state = State.IDLE
    capture_buffer = bytearray()
    lookback_buffer: deque[bytes] = deque(maxlen=LOOKBACK_BUFFER_CHUNKS)
    wake_at = 0.0
    speech_started_at = 0.0
    worker_state = WorkerState()

    try:
        while True:
            if _process_commands(cmd_q, speaker, worker_state):
                break

            try:
                chunk = audio_q.get(timeout=AUDIO_POLL_TIMEOUT_S)
            except queue.Empty:
                continue

            if state is State.IDLE:
                if time.monotonic() < worker_state.followup_deadline:
                    log(f"opening follow-up window ({FOLLOWUP_WINDOW_S:.0f}s, no wake needed)")
                    state = State.AWAITING_FOLLOWUP
                    capture_buffer.clear()
                    lookback_buffer.clear()
                    vad.reset()
                    continue
                score = wake.predict(chunk)
                if score >= wake.threshold:
                    emit("wake", score=round(score, 3))
                    cue_timer = Timer(WAKE_CUE_DELAY_S, play_wake_cue)
                    cue_timer.daemon = True
                    cue_timer.start()
                    state = State.AWAITING_SPEECH
                    capture_buffer.clear()
                    lookback_buffer.clear()
                    wake_at = time.monotonic()
                    worker_state.followup_deadline = 0.0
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
                    worker_state.followup_deadline = 0.0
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
                    worker_state.followup_deadline = 0.0
                elif time.monotonic() >= worker_state.followup_deadline:
                    log("follow-up window expired; next turn needs wake word")
                    state = State.IDLE
                    worker_state.followup_deadline = 0.0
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
        _wait_for_tts_shutdown(speaker, worker_state)
        audio.stop()

    return 0


def _wait_for_tts_shutdown(speaker: PiperSpeaker | None, worker_state: WorkerState) -> None:
    """Give an in-flight speak() a brief window to emit speaking_end
    cleanly. Without this, the daemon thread is killed when main exits
    and the final event is lost."""
    thread = worker_state.speak_thread
    if thread is None or not thread.is_alive():
        return
    if speaker is not None:
        speaker.interrupt()
    thread.join(timeout=SHUTDOWN_TTS_JOIN_TIMEOUT_S)


if __name__ == "__main__":
    sys.exit(main())
