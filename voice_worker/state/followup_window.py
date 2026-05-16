"""Track the post-TTS listening window.

Single responsibility: own the deadline timestamp for the follow-up
listening window with thread-safe access. The writer is the daemon
thread that handles TTS — it calls `arm()` when `speaking_end` fires;
the readers are the main thread driving the state machine — they call
`active()` / `expired()` each tick. An explicit `threading.Lock`
replaces the implicit-via-GIL atomicity that previously worked by
accident on a bare float, making the cross-thread contract visible
and matching the Ruby-side `TurnLock` precedent.
"""
from __future__ import annotations

import threading
import time
from typing import Callable


class FollowupWindow:
    DEFAULT_WINDOW_S = 30.0

    def __init__(
        self,
        window_s: float = DEFAULT_WINDOW_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._window_s = window_s
        self._clock = clock
        self._lock = threading.Lock()
        self._deadline = 0.0

    @property
    def window_s(self) -> float:
        return self._window_s

    def arm(self) -> None:
        """Open the follow-up window for `window_s` seconds from now."""
        with self._lock:
            self._deadline = self._clock() + self._window_s

    def disarm(self) -> None:
        """Close the window immediately. Subsequent `active()` and
        `expired()` calls return False until the next `arm()`."""
        with self._lock:
            self._deadline = 0.0

    def active(self) -> bool:
        """True while the window is open and the current time is before
        the deadline. Returns False before any `arm()` and after `disarm()`."""
        with self._lock:
            return self._deadline > 0 and self._clock() < self._deadline

    def expired(self) -> bool:
        """True only after the window was armed and the deadline has
        passed. Returns False before any `arm()` and after `disarm()`."""
        with self._lock:
            return self._deadline > 0 and self._clock() >= self._deadline
