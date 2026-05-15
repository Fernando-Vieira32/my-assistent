"""Schedule the "I'm listening" chime that follows a wake event.

Single responsibility: arm a `threading.Timer` to fire the chime
`delay_s` seconds after `schedule()` is called, and cancel any prior
pending Timer first so wake-word flapping (multiple wake events in
quick succession) doesn't queue overlapping chimes — only the most
recent schedule fires.
"""
from __future__ import annotations

from threading import Timer
from typing import Callable

from audio.audio_io import play_wake_cue


class WakeCueScheduler:
    DEFAULT_DELAY_S = 1.0

    def __init__(
        self,
        delay_s: float = DEFAULT_DELAY_S,
        player: Callable[[], None] = play_wake_cue,
    ) -> None:
        self._delay_s = delay_s
        self._player = player
        self._pending: Timer | None = None

    def schedule(self) -> None:
        """Arm the chime to play `delay_s` seconds from now. Cancels
        any prior pending Timer so wake flap doesn't stack chimes."""
        self.cancel()
        timer = Timer(self._delay_s, self._player)
        timer.daemon = True
        timer.start()
        self._pending = timer

    def cancel(self) -> None:
        """Cancel a pending chime that hasn't fired yet. No-op if the
        Timer already fired or nothing is pending."""
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None
