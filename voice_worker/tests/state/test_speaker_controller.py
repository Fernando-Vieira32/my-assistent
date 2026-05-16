"""Tests for state.speaker_controller.SpeakerController."""
from __future__ import annotations

import threading
from unittest.mock import MagicMock

import pytest

from state.followup_window import FollowupWindow
from state.speaker_controller import SpeakerController

from conftest import EventRecorder


class FakeSpeaker:
    """In-test stand-in for ``PiperSpeaker``.

    ``release()`` lets the test unblock the daemon's ``speak()`` call
    deterministically, so assertions don't race a real audio playback.
    """

    description = "fake:test-voice"

    def __init__(self, *, raises: BaseException | None = None, aborted: bool = False) -> None:
        self._raises = raises
        self._aborted = aborted
        self._gate = threading.Event()
        self.speak_calls: list[str] = []
        self.interrupt_calls = 0

    def speak(self, text: str) -> bool:
        self.speak_calls.append(text)
        self._gate.wait(timeout=2.0)
        if self._raises is not None:
            raise self._raises
        return self._aborted

    def interrupt(self) -> None:
        self.interrupt_calls += 1
        self._gate.set()

    def release(self) -> None:
        """Unblock the speak() call so the daemon thread can finish."""
        self._gate.set()


@pytest.fixture
def followup() -> MagicMock:
    return MagicMock(spec=FollowupWindow)


def _wait_for_thread_to_finish(controller: SpeakerController, timeout: float = 2.0) -> None:
    thread = controller._thread
    if thread is not None:
        thread.join(timeout=timeout)
        assert not thread.is_alive(), "speak() daemon did not finish in time"


class TestSpeakWithoutSpeaker:
    @pytest.fixture
    def controller(self, followup: MagicMock, event_recorder: EventRecorder) -> SpeakerController:
        return SpeakerController(speaker=None, followup=followup, emitter=event_recorder)

    def test_emits_recoverable_error(
        self, controller: SpeakerController, event_recorder: EventRecorder
    ) -> None:
        controller.speak("olá")
        assert event_recorder.payload_for("error") == {
            "phase": "speak",
            "message": "tts not loaded",
            "recoverable": True,
        }

    def test_does_not_arm_followup(self, controller: SpeakerController, followup: MagicMock) -> None:
        controller.speak("olá")
        followup.arm.assert_not_called()

    def test_description_reports_unavailable(self, controller: SpeakerController) -> None:
        assert controller.description == "unavailable"

    def test_interrupt_is_a_no_op(self, controller: SpeakerController) -> None:
        controller.interrupt()  # must not raise

    def test_drain_is_a_no_op(self, controller: SpeakerController) -> None:
        controller.drain(timeout=0.01)  # must not raise


class TestSpeakSuccess:
    @pytest.fixture
    def speaker(self) -> FakeSpeaker:
        return FakeSpeaker()

    @pytest.fixture
    def controller(
        self, speaker: FakeSpeaker, followup: MagicMock, event_recorder: EventRecorder
    ) -> SpeakerController:
        return SpeakerController(speaker=speaker, followup=followup, emitter=event_recorder)

    def test_forwards_text_to_speaker(self, controller: SpeakerController, speaker: FakeSpeaker) -> None:
        controller.speak("olá mundo")
        speaker.release()
        _wait_for_thread_to_finish(controller)
        assert speaker.speak_calls == ["olá mundo"]

    def test_emits_start_and_end_around_speak(
        self, controller: SpeakerController, speaker: FakeSpeaker, event_recorder: EventRecorder
    ) -> None:
        controller.speak("olá")
        speaker.release()
        _wait_for_thread_to_finish(controller)
        assert event_recorder.names() == ["speaking_start", "speaking_end"]
        assert event_recorder.payload_for("speaking_end") == {"aborted": False}

    def test_arms_followup_after_playback(
        self, controller: SpeakerController, speaker: FakeSpeaker, followup: MagicMock
    ) -> None:
        controller.speak("olá")
        speaker.release()
        _wait_for_thread_to_finish(controller)
        followup.arm.assert_called_once()


class TestSpeakWhenSpeakerRaises:
    @pytest.fixture
    def speaker(self) -> FakeSpeaker:
        return FakeSpeaker(raises=RuntimeError("audio device gone"))

    @pytest.fixture
    def controller(
        self, speaker: FakeSpeaker, followup: MagicMock, event_recorder: EventRecorder
    ) -> SpeakerController:
        return SpeakerController(speaker=speaker, followup=followup, emitter=event_recorder)

    def test_emits_error_event(
        self, controller: SpeakerController, speaker: FakeSpeaker, event_recorder: EventRecorder
    ) -> None:
        controller.speak("olá")
        speaker.release()
        _wait_for_thread_to_finish(controller)
        assert event_recorder.payload_for("error") == {
            "phase": "tts",
            "message": "audio device gone",
            "recoverable": True,
        }

    def test_emits_speaking_end_with_aborted_true(
        self, controller: SpeakerController, speaker: FakeSpeaker, event_recorder: EventRecorder
    ) -> None:
        controller.speak("olá")
        speaker.release()
        _wait_for_thread_to_finish(controller)
        assert event_recorder.payload_for("speaking_end") == {"aborted": True}

    def test_arms_followup_even_on_error(
        self, controller: SpeakerController, speaker: FakeSpeaker, followup: MagicMock
    ) -> None:
        controller.speak("olá")
        speaker.release()
        _wait_for_thread_to_finish(controller)
        followup.arm.assert_called_once()


class TestSpeakWhenSpeakerAborts:
    @pytest.fixture
    def speaker(self) -> FakeSpeaker:
        return FakeSpeaker(aborted=True)

    @pytest.fixture
    def controller(
        self, speaker: FakeSpeaker, followup: MagicMock, event_recorder: EventRecorder
    ) -> SpeakerController:
        return SpeakerController(speaker=speaker, followup=followup, emitter=event_recorder)

    def test_speaking_end_reports_aborted_true(
        self, controller: SpeakerController, speaker: FakeSpeaker, event_recorder: EventRecorder
    ) -> None:
        controller.speak("olá")
        speaker.release()
        _wait_for_thread_to_finish(controller)
        assert event_recorder.payload_for("speaking_end") == {"aborted": True}


class TestInterrupt:
    def test_forwards_to_speaker(self, followup: MagicMock, event_recorder: EventRecorder) -> None:
        speaker = FakeSpeaker()
        controller = SpeakerController(speaker=speaker, followup=followup, emitter=event_recorder)
        controller.interrupt()
        assert speaker.interrupt_calls == 1


class TestDrain:
    def test_no_op_when_nothing_speaking(self, followup: MagicMock, event_recorder: EventRecorder) -> None:
        speaker = FakeSpeaker()
        controller = SpeakerController(speaker=speaker, followup=followup, emitter=event_recorder)
        controller.drain(timeout=0.05)  # must not raise

    def test_interrupts_and_joins_live_speak_thread(
        self, followup: MagicMock, event_recorder: EventRecorder
    ) -> None:
        speaker = FakeSpeaker()
        controller = SpeakerController(speaker=speaker, followup=followup, emitter=event_recorder)
        controller.speak("olá")
        controller.drain(timeout=2.0)
        # interrupt() must have fired and the thread joined cleanly.
        assert speaker.interrupt_calls == 1
        assert controller._thread is not None
        assert controller._thread.is_alive() is False
