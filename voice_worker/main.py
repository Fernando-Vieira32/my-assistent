"""Voice worker entry point.

Bootstrap the audio + IPC + state pipeline and run the Worker.
Mirrors the Ruby-side `bin/assistant`: composition only, no logic.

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
from worker import Worker


def build() -> Worker | None:
    """Load models and wire all collaborators. Returns None on fatal
    boot error (after emitting a structured `error` event)."""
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

    audio_q: "queue.Queue[bytes]" = queue.Queue(maxsize=Worker.AUDIO_QUEUE_MAX)
    followup = FollowupWindow()
    cue = WakeCueScheduler()
    speaker_ctl = SpeakerController(speaker=speaker, followup=followup)
    pump = CommandPump()
    dispatcher = CommandDispatcher(speaker_ctl=speaker_ctl)
    machine = TurnStateMachine(wake=wake, vad=vad, stt=stt, cue=cue, followup=followup)
    audio = AudioInput(audio_q)

    return Worker(
        audio=audio,
        audio_q=audio_q,
        pump=pump,
        dispatcher=dispatcher,
        machine=machine,
        speaker_ctl=speaker_ctl,
        stt_description=stt.description,
        wake_description=f"openwakeword:{wake.model_name}",
    )


if __name__ == "__main__":
    worker = build()
    sys.exit(1 if worker is None else worker.run())
