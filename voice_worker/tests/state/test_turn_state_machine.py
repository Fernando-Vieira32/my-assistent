"""Tests for state.turn_state_machine.TurnStateMachine.

Strategy: drive the machine via its single public method ``tick()``,
and inspect side-effects on the injected collaborators
(``WakeWordEngine``, ``SileroVad``, ``WakeCueScheduler``,
``FollowupWindow``, ``WhisperTranscriber``) plus the event recorder.
All collaborators are stubbed so no real model weights load.
"""
from __future__ import annotations

import threading
from typing import Iterator
from unittest.mock import MagicMock

import pytest

from audio.stt import TranscriptionResult, WhisperTranscriber
from audio.vad import SileroVad, VadEvent
from audio.wake_word import WakeWordEngine
from state.followup_window import FollowupWindow
from state.turn_state_machine import TurnStateMachine
from state.wake_cue_scheduler import WakeCueScheduler

from conftest import EventRecorder, FakeClock

# A 1024-byte chunk is intentionally arbitrary; the machine treats audio
# as opaque bytes and only the collaborators inspect content.
DUMMY_CHUNK = b"\x00" * 1024


def _transcription(text: str = "olá", no_speech: float = 0.01, duration: float = 1.2) -> TranscriptionResult:
    return TranscriptionResult(text=text, no_speech_prob=no_speech, duration_s=duration)


@pytest.fixture
def wake() -> MagicMock:
    mock = MagicMock(spec=WakeWordEngine)
    mock.threshold = 0.5
    mock.predict.return_value = 0.0  # default: never wakes
    return mock


@pytest.fixture
def vad() -> MagicMock:
    mock = MagicMock(spec=SileroVad)
    mock.process.return_value = VadEvent.NONE
    return mock


@pytest.fixture
def stt() -> MagicMock:
    mock = MagicMock(spec=WhisperTranscriber)
    mock.transcribe.return_value = _transcription()
    return mock


@pytest.fixture
def cue() -> MagicMock:
    return MagicMock(spec=WakeCueScheduler)


@pytest.fixture
def followup() -> MagicMock:
    mock = MagicMock(spec=FollowupWindow)
    mock.window_s = 30.0
    mock.active.return_value = False
    mock.expired.return_value = False
    return mock


@pytest.fixture
def machine(
    wake: MagicMock,
    vad: MagicMock,
    stt: MagicMock,
    cue: MagicMock,
    followup: MagicMock,
    event_recorder: EventRecorder,
    fake_clock: FakeClock,
    null_logger,
) -> TurnStateMachine:
    return TurnStateMachine(
        wake=wake, vad=vad, stt=stt, cue=cue, followup=followup,
        emitter=event_recorder, logger=null_logger, clock=fake_clock,
    )


def _enter_recording(
    machine: TurnStateMachine,
    wake: MagicMock,
    vad: MagicMock,
    fake_clock: FakeClock,
) -> None:
    """Drive the machine IDLE → AWAITING_SPEECH → RECORDING."""
    wake.predict.return_value = 0.9
    machine.tick(DUMMY_CHUNK)  # IDLE → AWAITING_SPEECH
    fake_clock.advance(2.0)  # past WAKE_PRE_ROLL_DISCARD_S (1.4s)
    vad.process.return_value = VadEvent.SPEECH_STARTED
    machine.tick(DUMMY_CHUNK)  # AWAITING_SPEECH → RECORDING
    vad.process.return_value = VadEvent.NONE


class TestIdleNoWake:
    def test_below_threshold_score_does_not_emit_wake(
        self, machine: TurnStateMachine, wake: MagicMock, event_recorder: EventRecorder
    ) -> None:
        wake.predict.return_value = 0.4
        machine.tick(DUMMY_CHUNK)
        assert "wake" not in event_recorder.names()

    def test_does_not_schedule_cue(
        self, machine: TurnStateMachine, wake: MagicMock, cue: MagicMock
    ) -> None:
        wake.predict.return_value = 0.4
        machine.tick(DUMMY_CHUNK)
        cue.schedule.assert_not_called()


class TestIdleWakeDetected:
    @pytest.fixture
    def _detected(self, machine: TurnStateMachine, wake: MagicMock) -> None:
        wake.predict.return_value = 0.92
        machine.tick(DUMMY_CHUNK)

    @pytest.mark.usefixtures("_detected")
    class TestSideEffects:
        def test_emits_wake_event(self, event_recorder: EventRecorder) -> None:
            assert event_recorder.payload_for("wake") == {"score": 0.92}

        def test_schedules_cue(self, cue: MagicMock) -> None:
            cue.schedule.assert_called_once()

        def test_disarms_followup_window(self, followup: MagicMock) -> None:
            followup.disarm.assert_called()

        def test_resets_vad(self, vad: MagicMock) -> None:
            vad.reset.assert_called()


class TestAwaitingSpeechPreRollDiscard:
    """Frames received within WAKE_PRE_ROLL_DISCARD_S (1.4s) after the
    wake event are dropped — neither VAD nor lookback see them, so the
    wake-word's own audio tail can't trigger a spurious SPEECH_STARTED."""

    def test_does_not_feed_vad_during_discard_window(
        self,
        machine: TurnStateMachine,
        wake: MagicMock,
        vad: MagicMock,
        fake_clock: FakeClock,
    ) -> None:
        wake.predict.return_value = 0.9
        machine.tick(DUMMY_CHUNK)  # enter AWAITING_SPEECH
        vad.process.reset_mock()
        fake_clock.advance(0.5)  # still within 1.4s discard window
        machine.tick(DUMMY_CHUNK)
        vad.process.assert_not_called()


class TestAwaitingSpeechNoSpeechTimeout:
    def test_returns_to_idle_after_timeout_and_resets_wake(
        self,
        machine: TurnStateMachine,
        wake: MagicMock,
        vad: MagicMock,
        fake_clock: FakeClock,
        event_recorder: EventRecorder,
    ) -> None:
        wake.predict.return_value = 0.9
        machine.tick(DUMMY_CHUNK)
        # Past discard (1.4s) AND past no-speech timeout (3s) → total 4.5s
        fake_clock.advance(4.5)
        machine.tick(DUMMY_CHUNK)
        wake.reset.assert_called()
        # A subsequent low-score tick must NOT emit transcript (we're IDLE again).
        wake.predict.return_value = 0.0
        machine.tick(DUMMY_CHUNK)
        assert "transcript" not in event_recorder.names()


class TestAwaitingSpeechVadStart:
    def test_transitions_to_recording_and_disarms_followup(
        self,
        machine: TurnStateMachine,
        wake: MagicMock,
        vad: MagicMock,
        fake_clock: FakeClock,
        followup: MagicMock,
    ) -> None:
        _enter_recording(machine, wake, vad, fake_clock)
        # disarm() is called on AWAITING_SPEECH entry AND on RECORDING entry.
        assert followup.disarm.call_count >= 2


class TestRecordingSpeechEnd:
    def test_calls_transcribe_and_emits_transcript(
        self,
        machine: TurnStateMachine,
        wake: MagicMock,
        vad: MagicMock,
        stt: MagicMock,
        fake_clock: FakeClock,
        event_recorder: EventRecorder,
    ) -> None:
        _enter_recording(machine, wake, vad, fake_clock)
        stt.transcribe.return_value = _transcription(text="que horas são", no_speech=0.02, duration=1.5)
        vad.process.return_value = VadEvent.SPEECH_ENDED
        machine.tick(DUMMY_CHUNK)

        stt.transcribe.assert_called_once()
        assert event_recorder.payload_for("transcript") == {
            "text": "que horas são",
            "no_speech_prob": 0.02,
            "duration_s": 1.5,
        }

    def test_includes_filtered_reason_when_set(
        self,
        machine: TurnStateMachine,
        wake: MagicMock,
        vad: MagicMock,
        stt: MagicMock,
        fake_clock: FakeClock,
        event_recorder: EventRecorder,
    ) -> None:
        _enter_recording(machine, wake, vad, fake_clock)
        stt.transcribe.return_value = TranscriptionResult(
            text="", no_speech_prob=0.9, duration_s=1.0, filtered_reason="low_energy",
        )
        vad.process.return_value = VadEvent.SPEECH_ENDED
        machine.tick(DUMMY_CHUNK)

        assert event_recorder.payload_for("transcript")["filtered"] == "low_energy"

    def test_resets_wake_engine_on_idle(
        self,
        machine: TurnStateMachine,
        wake: MagicMock,
        vad: MagicMock,
        fake_clock: FakeClock,
    ) -> None:
        _enter_recording(machine, wake, vad, fake_clock)
        wake.reset.reset_mock()
        vad.process.return_value = VadEvent.SPEECH_ENDED
        machine.tick(DUMMY_CHUNK)
        wake.reset.assert_called_once()


class TestRecordingCaptureTimeout:
    def test_transcribes_when_speech_runs_longer_than_capture_timeout(
        self,
        machine: TurnStateMachine,
        wake: MagicMock,
        vad: MagicMock,
        stt: MagicMock,
        fake_clock: FakeClock,
        event_recorder: EventRecorder,
    ) -> None:
        _enter_recording(machine, wake, vad, fake_clock)
        fake_clock.advance(TurnStateMachine.CAPTURE_TIMEOUT_S + 0.1)
        machine.tick(DUMMY_CHUNK)  # VAD still NONE, but timeout elapsed
        stt.transcribe.assert_called_once()
        assert "transcript" in event_recorder.names()


class TestIdleFollowupActive:
    def test_enters_awaiting_followup_without_wake_word(
        self,
        machine: TurnStateMachine,
        wake: MagicMock,
        vad: MagicMock,
        followup: MagicMock,
        event_recorder: EventRecorder,
    ) -> None:
        followup.active.return_value = True
        machine.tick(DUMMY_CHUNK)
        # Did NOT score the chunk for wake (we shortcut to AWAITING_FOLLOWUP).
        wake.predict.assert_not_called()
        # Did NOT emit a wake event.
        assert "wake" not in event_recorder.names()
        vad.reset.assert_called()


class TestAwaitingFollowupVadStart:
    def test_transitions_to_recording(
        self,
        machine: TurnStateMachine,
        vad: MagicMock,
        stt: MagicMock,
        followup: MagicMock,
        event_recorder: EventRecorder,
    ) -> None:
        followup.active.return_value = True
        machine.tick(DUMMY_CHUNK)  # IDLE → AWAITING_FOLLOWUP
        vad.process.return_value = VadEvent.SPEECH_STARTED
        machine.tick(DUMMY_CHUNK)  # AWAITING_FOLLOWUP → RECORDING

        vad.process.return_value = VadEvent.SPEECH_ENDED
        machine.tick(DUMMY_CHUNK)
        stt.transcribe.assert_called_once()
        assert "transcript" in event_recorder.names()


class TestAwaitingFollowupExpiry:
    def test_returns_to_idle_when_window_expires(
        self, machine: TurnStateMachine, vad: MagicMock, followup: MagicMock,
    ) -> None:
        followup.active.return_value = True
        machine.tick(DUMMY_CHUNK)  # IDLE → AWAITING_FOLLOWUP

        followup.active.return_value = False  # no longer active
        followup.expired.return_value = True
        followup.disarm.reset_mock()
        machine.tick(DUMMY_CHUNK)  # AWAITING_FOLLOWUP → IDLE

        followup.disarm.assert_called()


class TestThreadOwnership:
    def test_tick_from_other_thread_raises_assertion(
        self,
        machine: TurnStateMachine,
    ) -> None:
        captured: list[BaseException] = []

        def call_from_other_thread() -> None:
            try:
                machine.tick(DUMMY_CHUNK)
            except BaseException as exc:  # noqa: BLE001
                captured.append(exc)

        t = threading.Thread(target=call_from_other_thread)
        t.start()
        t.join(timeout=2.0)
        assert len(captured) == 1
        assert isinstance(captured[0], AssertionError)
