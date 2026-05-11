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
from enum import Enum
from typing import Any

from audio_io import AudioInput
from events import emit, log, parse_command
from stt import WhisperTranscriber
from vad import SileroVad
from wake_word import OpenWakeWordEngine

CAPTURE_TIMEOUT_S = 15.0
AUDIO_QUEUE_MAX = 50
AUDIO_POLL_TIMEOUT_S = 0.1
# Drop the first few hundred ms of audio after wake detection so the tail
# of the wake word itself does not leak into the captured utterance and
# get transcribed as "Jarvis" / "Jards" prefixed onto the user's speech.
WAKE_PRE_ROLL_DISCARD_S = 0.6


class State(Enum):
    IDLE = "idle"
    CAPTURING = "capturing"


def _drain_stdin(cmd_q: "queue.Queue[dict[str, Any]]") -> None:
    """Daemon thread: forward stdin command lines into the queue, signal EOF."""
    for line in sys.stdin:
        cmd = parse_command(line)
        if cmd is not None:
            cmd_q.put(cmd)
    cmd_q.put({"action": "shutdown"})


def _load_modules() -> tuple[OpenWakeWordEngine, SileroVad, WhisperTranscriber] | None:
    """Load wake/VAD/STT models. Emit a fatal error event on failure."""
    try:
        log("loading models (first run may take a moment)")
        wake = OpenWakeWordEngine()
        vad = SileroVad()
        stt = WhisperTranscriber()
    except Exception as exc:  # noqa: BLE001 — surface any boot failure verbatim
        emit("error", phase="boot", message=str(exc), recoverable=False)
        return None
    return wake, vad, stt


def _start_audio(audio_q: "queue.Queue[bytes]") -> AudioInput | None:
    audio = AudioInput(audio_q)
    try:
        audio.start()
    except Exception as exc:  # noqa: BLE001
        emit("error", phase="audio_init", message=str(exc), recoverable=False)
        return None
    return audio


def _shutdown_requested(cmd_q: "queue.Queue[dict[str, Any]]") -> bool:
    try:
        cmd = cmd_q.get_nowait()
    except queue.Empty:
        return False
    return cmd.get("action") == "shutdown"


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
    wake, vad, stt = loaded

    audio_q: "queue.Queue[bytes]" = queue.Queue(maxsize=AUDIO_QUEUE_MAX)
    cmd_q: "queue.Queue[dict[str, Any]]" = queue.Queue()

    threading.Thread(target=_drain_stdin, args=(cmd_q,), daemon=True).start()

    audio = _start_audio(audio_q)
    if audio is None:
        return 1

    emit("ready", stt=stt.description, tts="not_loaded", wake=f"openwakeword:{wake.model_name}")

    state = State.IDLE
    capture_buffer = bytearray()
    capture_start = 0.0

    try:
        while True:
            if _shutdown_requested(cmd_q):
                break

            try:
                chunk = audio_q.get(timeout=AUDIO_POLL_TIMEOUT_S)
            except queue.Empty:
                continue

            if state is State.IDLE:
                score = wake.predict(chunk)
                if score >= wake.threshold:
                    emit("wake", score=round(score, 3))
                    state = State.CAPTURING
                    capture_buffer.clear()
                    capture_start = time.monotonic()
                    vad.reset()
            else:  # State.CAPTURING
                elapsed = time.monotonic() - capture_start
                if elapsed < WAKE_PRE_ROLL_DISCARD_S:
                    # Still inside the wake-word's audio tail — drop the frame
                    # so VAD does not see it and the buffer stays clean.
                    continue
                capture_buffer.extend(chunk)
                ended = vad.process(chunk)
                if ended or elapsed > CAPTURE_TIMEOUT_S:
                    result = stt.transcribe(bytes(capture_buffer))
                    _emit_transcript(result)
                    state = State.IDLE
                    capture_buffer.clear()
    finally:
        audio.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
