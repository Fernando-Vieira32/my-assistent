"""Route one parsed command to its handler.

Single responsibility: given one parsed command dict, dispatch to the
appropriate method on the `SpeakerController`. No I/O, no threads,
no None-checks (the controller absorbs the speaker-is-None case).
Unknown actions are silently ignored to preserve existing behavior.
"""
from __future__ import annotations

from typing import Any

from state.speaker_controller import SpeakerController


class CommandDispatcher:
    def __init__(self, speaker_ctl: SpeakerController) -> None:
        self._speaker_ctl = speaker_ctl

    def dispatch(self, cmd: dict[str, Any]) -> bool:
        """Route one command. Returns True if shutdown was requested,
        False otherwise."""
        action = cmd.get("action")
        if action == "shutdown":
            return True
        if action == "speak":
            text = (cmd.get("text") or "").strip()
            if text:
                self._speaker_ctl.speak(text)
        elif action == "interrupt":
            self._speaker_ctl.interrupt()
        return False
