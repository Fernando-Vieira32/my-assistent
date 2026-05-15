"""Voice worker entry point.

Bootstraps the audio pipeline + command pipeline + state machine and
runs the main loop. All business logic lives in the audio/, ipc/, and
state/ subpackages; this file is just the wiring root, symmetrical
with `bin/assistant` on the Ruby side.

Run standalone (after `bin/setup-voice`):

    voice_worker/venv/bin/python -u voice_worker/main.py

Shut down via Ctrl-D (stdin EOF) or `{"action":"shutdown"}` on stdin.
"""
from __future__ import annotations

import queue
import sys

from audio.audio_io import AudioInput
from audio.stt import WhisperTranscriber
from audio.tts import PiperSpeaker
from audio.vad import SileroVad
from audio.wake_word import OpenWakeWordEngine
from ipc.command_dispatcher import CommandDispatcher
from ipc.command_pump import CommandPump
from ipc.events import emit, log
from state.followup_window import FollowupWindow
from state.speaker_controller import SpeakerController
from state.turn_state_machine import TurnStateMachine
from state.wake_cue_scheduler import WakeCueScheduler

AUDIO_QUEUE_MAX = 50
AUDIO_POLL_TIMEOUT_S = 0.1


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


def _drain_commands(pump: CommandPump, dispatcher: CommandDispatcher) -> bool:
    """Pop all pending commands and dispatch each. Returns True if any
    command requested shutdown."""
    while True:
        cmd = pump.next()
        if cmd is None:
            return False
        if dispatcher.dispatch(cmd):
            return True


def main() -> int:
    loaded = _load_modules()
    if loaded is None:
        return 1
    wake, vad, stt, speaker = loaded

    audio_q: "queue.Queue[bytes]" = queue.Queue(maxsize=AUDIO_QUEUE_MAX)

    audio = _start_audio(audio_q)
    if audio is None:
        return 1

    followup_window = FollowupWindow()
    cue_scheduler = WakeCueScheduler()
    speaker_ctl = SpeakerController(speaker=speaker, followup=followup_window)
    pump = CommandPump()
    pump.start()
    dispatcher = CommandDispatcher(speaker_ctl=speaker_ctl)
    machine = TurnStateMachine(
        wake=wake,
        vad=vad,
        stt=stt,
        cue=cue_scheduler,
        followup=followup_window,
    )

    emit(
        "ready",
        stt=stt.description,
        tts=speaker_ctl.description,
        wake=f"openwakeword:{wake.model_name}",
    )

    try:
        while True:
            if _drain_commands(pump, dispatcher):
                break
            try:
                chunk = audio_q.get(timeout=AUDIO_POLL_TIMEOUT_S)
            except queue.Empty:
                continue
            machine.tick(chunk)
    finally:
        speaker_ctl.drain()
        audio.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
