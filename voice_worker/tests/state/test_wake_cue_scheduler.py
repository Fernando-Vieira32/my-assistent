"""Tests for state.wake_cue_scheduler.WakeCueScheduler."""
from __future__ import annotations

import threading

import pytest

from state.wake_cue_scheduler import WakeCueScheduler


class RecordingPlayer:
    """Synchronizable stand-in for ``audio.audio_io.play_wake_cue``.

    Counts calls and exposes an ``Event`` so tests block on the Timer
    actually firing instead of sleeping for a heuristic interval.
    """

    def __init__(self) -> None:
        self.calls = 0
        self.fired = threading.Event()

    def __call__(self) -> None:
        self.calls += 1
        self.fired.set()


@pytest.fixture
def player() -> RecordingPlayer:
    return RecordingPlayer()


@pytest.fixture
def scheduler(player: RecordingPlayer) -> WakeCueScheduler:
    # Short delay keeps tests fast while staying above scheduler jitter
    # on a loaded CI box.
    return WakeCueScheduler(delay_s=0.05, player=player)


class TestSchedule:
    def test_fires_player_after_delay(self, scheduler: WakeCueScheduler, player: RecordingPlayer) -> None:
        scheduler.schedule()
        assert player.fired.wait(timeout=1.0) is True
        assert player.calls == 1

    def test_re_scheduling_cancels_prior_timer(
        self, scheduler: WakeCueScheduler, player: RecordingPlayer
    ) -> None:
        # The two schedule() calls happen microseconds apart, comfortably
        # within the 50 ms delay, so the first Timer must be cancelled
        # before it could fire. Only the second Timer should reach the
        # player.
        scheduler.schedule()
        scheduler.schedule()
        assert player.fired.wait(timeout=1.0) is True
        # Give any stale (un-cancelled) Timer a chance to also fire.
        threading.Event().wait(0.1)
        assert player.calls == 1


class TestCancel:
    def test_prevents_pending_player_from_firing(self, player: RecordingPlayer) -> None:
        scheduler = WakeCueScheduler(delay_s=5.0, player=player)
        scheduler.schedule()
        scheduler.cancel()
        assert player.fired.wait(timeout=0.2) is False
        assert player.calls == 0

    def test_is_idempotent_when_nothing_pending(self, scheduler: WakeCueScheduler) -> None:
        scheduler.cancel()
        scheduler.cancel()  # must not raise

    def test_is_idempotent_after_player_fired(
        self, scheduler: WakeCueScheduler, player: RecordingPlayer
    ) -> None:
        scheduler.schedule()
        assert player.fired.wait(timeout=1.0) is True
        scheduler.cancel()  # must not raise
