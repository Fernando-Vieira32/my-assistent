"""Composition root + main event loop.

Single responsibility: own the run/stop lifecycle of the voice worker.
Start audio + the command pump, emit `ready` once everything is live,
drain commands and tick the state machine in lockstep, and on
shutdown order pump.stop → audio.stop → speaker.drain so the final
`speaking_end` event fires before the process exits.

Catches only KeyboardInterrupt (clean exit code 0). Everything else
propagates so unrecoverable failures (OOM, model corruption, etc.)
surface as Python tracebacks instead of getting silently swallowed.
"""
from __future__ import annotations

import queue
from typing import Callable

from audio.audio_io import AudioInput
from ipc.command_dispatcher import CommandDispatcher
from ipc.command_pump import CommandPump
from ipc.events import emit
from state.speaker_controller import SpeakerController
from state.turn_state_machine import TurnStateMachine


class Worker:
    AUDIO_QUEUE_MAX = 50
    AUDIO_POLL_TIMEOUT_S = 0.1

    def __init__(
        self,
        audio: AudioInput,
        audio_q: "queue.Queue[bytes]",
        pump: CommandPump,
        dispatcher: CommandDispatcher,
        machine: TurnStateMachine,
        speaker_ctl: SpeakerController,
        stt_description: str,
        wake_description: str,
        emitter: Callable[..., None] = emit,
    ) -> None:
        self._audio = audio
        self._audio_q = audio_q
        self._pump = pump
        self._dispatcher = dispatcher
        self._machine = machine
        self._speaker_ctl = speaker_ctl
        self._stt_description = stt_description
        self._wake_description = wake_description
        self._emit = emitter

    def run(self) -> int:
        """Start the audio pipeline + command pump, emit `ready`, then
        loop until shutdown. Returns the process exit code."""
        try:
            self._audio.start()
        except Exception as exc:  # noqa: BLE001
            self._emit("error", phase="audio_init", message=str(exc), recoverable=False)
            return 1

        self._pump.start()
        self._emit(
            "ready",
            stt=self._stt_description,
            tts=self._speaker_ctl.description,
            wake=self._wake_description,
        )

        try:
            while True:
                if self._drain_commands():
                    break
                try:
                    chunk = self._audio_q.get(timeout=self.AUDIO_POLL_TIMEOUT_S)
                except queue.Empty:
                    continue
                self._machine.tick(chunk)
        except KeyboardInterrupt:
            # Clean exit on Ctrl-C — finally below runs the ordered stop.
            pass
        finally:
            self.stop()
        return 0

    def stop(self) -> None:
        """Ordered shutdown — the order matters:

          1. pump.stop()        — no new commands enter the queue.
          2. audio.stop()       — no new chunks reach the loop.
          3. speaker_ctl.drain() — give an in-flight TTS thread a
             brief window to emit `speaking_end` before daemon-thread
             death at process exit drops the final event.
        """
        self._pump.stop()
        self._audio.stop()
        self._speaker_ctl.drain()

    def _drain_commands(self) -> bool:
        """Pop all pending commands and dispatch each. Returns True if
        any command requested shutdown."""
        while True:
            cmd = self._pump.next()
            if cmd is None:
                return False
            if self._dispatcher.dispatch(cmd):
                return True
