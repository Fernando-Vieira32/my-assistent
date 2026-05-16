"""Root conftest for voice_worker tests.

Two responsibilities:

1. Make production imports (``from state.x import Y``) resolve under
   pytest the same way they do under ``main.py``.
2. Provide deterministic substitutes for the two non-deterministic
   inputs production classes accept by DI: the wall clock and the
   structured event emitter. Tests opt in via fixtures; production
   code stays unchanged.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

import pytest

WORKER_ROOT = Path(__file__).resolve().parent
if str(WORKER_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKER_ROOT))


class FakeClock:
    """Monotonic clock under test control.

    Replaces ``time.monotonic`` in production classes that accept a
    ``clock`` callable. Tests advance time via ``advance(seconds)``;
    no real sleep, no flake from CI scheduler jitter.
    """

    def __init__(self, start: float = 0.0) -> None:
        self._now = start

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


class EventRecorder:
    """Capture ``emit(event, **payload)`` calls in order.

    Replaces ``ipc.events.emit`` in production classes that accept an
    ``emitter`` callable. Tests assert on ``events`` (list of
    ``(name, payload)`` tuples) instead of reading stdout.
    """

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, event: str, **payload: Any) -> None:
        self.events.append((event, dict(payload)))

    def names(self) -> list[str]:
        return [name for name, _ in self.events]

    def payload_for(self, event: str) -> dict[str, Any]:
        for name, payload in self.events:
            if name == event:
                return payload
        raise AssertionError(f"event {event!r} not recorded; got {self.names()!r}")


@pytest.fixture
def fake_clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def event_recorder() -> EventRecorder:
    return EventRecorder()


@pytest.fixture
def null_logger() -> Callable[[str], None]:
    """Silent stand-in for ``ipc.events.log`` in tests that don't care
    about log lines but need to satisfy the DI signature."""

    def _log(_message: str) -> None:
        return None

    return _log
