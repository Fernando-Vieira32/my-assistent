"""Read NDJSON commands from stdin into a thread-safe queue.

Single responsibility: spawn a daemon thread that blocks on the
stdin stream, parses each line via the injected parser, and pushes
parsed dicts into an internal queue that the main thread drains via
`next()`. The blocking `for line in stream` is uninterruptible from
another thread without OS-level signals, so `stop()` is documented
as a no-op — daemon thread + process exit handle teardown cleanly.
"""
from __future__ import annotations

import queue
import sys
import threading
from typing import Any, Callable, TextIO

from ipc.events import parse_command


class CommandPump:
    def __init__(
        self,
        stream: TextIO = sys.stdin,
        parser: Callable[[str], dict[str, Any] | None] = parse_command,
    ) -> None:
        self._stream = stream
        self._parser = parser
        self._queue: "queue.Queue[dict[str, Any]]" = queue.Queue()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Spawn the daemon reader thread. Idempotent."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._drain, daemon=True)
        self._thread.start()

    def next(self) -> dict[str, Any] | None:
        """Non-blocking. Returns the next pending command, or None
        if the queue is currently empty."""
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    def stop(self) -> None:
        """No-op: relies on `daemon=True` + process exit. The reader
        thread blocks in `for line in stream`, which is uninterruptible
        from another thread without OS-level signals. Switch to
        `select.select` only if hot-reload becomes a real requirement."""

    def _drain(self) -> None:
        for line in self._stream:
            cmd = self._parser(line)
            if cmd is not None:
                self._queue.put(cmd)
        # Stream EOF: inject synthetic shutdown so the main loop sees it.
        self._queue.put({"action": "shutdown"})
