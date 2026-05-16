"""Tests for ipc.command_dispatcher.CommandDispatcher."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from ipc.command_dispatcher import CommandDispatcher
from state.speaker_controller import SpeakerController


@pytest.fixture
def speaker_ctl() -> MagicMock:
    return MagicMock(spec=SpeakerController)


@pytest.fixture
def dispatcher(speaker_ctl: MagicMock) -> CommandDispatcher:
    return CommandDispatcher(speaker_ctl=speaker_ctl)


class TestDispatchShutdown:
    def test_returns_true(self, dispatcher: CommandDispatcher) -> None:
        assert dispatcher.dispatch({"action": "shutdown"}) is True

    def test_does_not_touch_speaker_controller(
        self, dispatcher: CommandDispatcher, speaker_ctl: MagicMock
    ) -> None:
        dispatcher.dispatch({"action": "shutdown"})
        speaker_ctl.speak.assert_not_called()
        speaker_ctl.interrupt.assert_not_called()


class TestDispatchSpeak:
    def test_forwards_text_to_speaker(
        self, dispatcher: CommandDispatcher, speaker_ctl: MagicMock
    ) -> None:
        dispatcher.dispatch({"action": "speak", "text": "olá"})
        speaker_ctl.speak.assert_called_once_with("olá")

    def test_strips_surrounding_whitespace(
        self, dispatcher: CommandDispatcher, speaker_ctl: MagicMock
    ) -> None:
        dispatcher.dispatch({"action": "speak", "text": "   olá   "})
        speaker_ctl.speak.assert_called_once_with("olá")

    def test_skips_when_text_is_empty(
        self, dispatcher: CommandDispatcher, speaker_ctl: MagicMock
    ) -> None:
        dispatcher.dispatch({"action": "speak", "text": ""})
        speaker_ctl.speak.assert_not_called()

    def test_skips_when_text_is_only_whitespace(
        self, dispatcher: CommandDispatcher, speaker_ctl: MagicMock
    ) -> None:
        dispatcher.dispatch({"action": "speak", "text": "   "})
        speaker_ctl.speak.assert_not_called()

    def test_skips_when_text_key_is_missing(
        self, dispatcher: CommandDispatcher, speaker_ctl: MagicMock
    ) -> None:
        dispatcher.dispatch({"action": "speak"})
        speaker_ctl.speak.assert_not_called()

    def test_returns_false(self, dispatcher: CommandDispatcher) -> None:
        assert dispatcher.dispatch({"action": "speak", "text": "oi"}) is False


class TestDispatchInterrupt:
    def test_forwards_to_speaker_controller(
        self, dispatcher: CommandDispatcher, speaker_ctl: MagicMock
    ) -> None:
        dispatcher.dispatch({"action": "interrupt"})
        speaker_ctl.interrupt.assert_called_once_with()

    def test_returns_false(self, dispatcher: CommandDispatcher) -> None:
        assert dispatcher.dispatch({"action": "interrupt"}) is False


class TestDispatchUnknown:
    @pytest.mark.parametrize("cmd", [{}, {"action": "bogus"}, {"action": None}])
    def test_returns_false_silently(
        self, dispatcher: CommandDispatcher, speaker_ctl: MagicMock, cmd: dict
    ) -> None:
        assert dispatcher.dispatch(cmd) is False
        speaker_ctl.speak.assert_not_called()
        speaker_ctl.interrupt.assert_not_called()
