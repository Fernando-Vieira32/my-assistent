"""Tests for state.followup_window.FollowupWindow."""
from __future__ import annotations

import threading

import pytest

from state.followup_window import FollowupWindow

from conftest import FakeClock


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(start=1000.0)


@pytest.fixture
def window(clock: FakeClock) -> FollowupWindow:
    return FollowupWindow(window_s=30.0, clock=clock)


class TestInitialState:
    def test_active_is_false(self, window: FollowupWindow) -> None:
        assert window.active() is False

    def test_expired_is_false(self, window: FollowupWindow) -> None:
        assert window.expired() is False

    def test_exposes_configured_window_s(self, window: FollowupWindow) -> None:
        assert window.window_s == 30.0


class TestArm:
    def test_active_becomes_true(self, window: FollowupWindow) -> None:
        window.arm()
        assert window.active() is True

    def test_expired_stays_false_before_deadline(self, window: FollowupWindow, clock: FakeClock) -> None:
        window.arm()
        clock.advance(29.999)
        assert window.expired() is False

    def test_active_becomes_false_at_deadline(self, window: FollowupWindow, clock: FakeClock) -> None:
        window.arm()
        clock.advance(30.0)
        assert window.active() is False

    def test_expired_becomes_true_at_deadline(self, window: FollowupWindow, clock: FakeClock) -> None:
        window.arm()
        clock.advance(30.0)
        assert window.expired() is True

    def test_re_arming_refreshes_deadline(self, window: FollowupWindow, clock: FakeClock) -> None:
        window.arm()
        clock.advance(20.0)
        window.arm()
        clock.advance(20.0)  # 40s total, but only 20s since latest arm
        assert window.active() is True


class TestDisarm:
    def test_active_becomes_false(self, window: FollowupWindow) -> None:
        window.arm()
        window.disarm()
        assert window.active() is False

    def test_expired_becomes_false(self, window: FollowupWindow, clock: FakeClock) -> None:
        window.arm()
        clock.advance(60.0)
        window.disarm()
        assert window.expired() is False

    def test_is_idempotent(self, window: FollowupWindow) -> None:
        window.disarm()
        window.disarm()
        assert window.active() is False


class TestThreadSafety:
    """The writer (TTS daemon) and reader (main loop) live on different
    threads. Verify concurrent arm/disarm/active never raises or wedges."""

    def test_concurrent_arm_and_read_does_not_raise(self, window: FollowupWindow) -> None:
        stop = threading.Event()
        errors: list[BaseException] = []

        def writer() -> None:
            try:
                while not stop.is_set():
                    window.arm()
                    window.disarm()
            except BaseException as exc:  # noqa: BLE001 — collect for assertion
                errors.append(exc)

        def reader() -> None:
            try:
                while not stop.is_set():
                    window.active()
                    window.expired()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
        for t in threads:
            t.start()
        stop_at = threading.Timer(0.2, stop.set)
        stop_at.start()
        for t in threads:
            t.join(timeout=2.0)
        stop_at.cancel()
        assert errors == []
