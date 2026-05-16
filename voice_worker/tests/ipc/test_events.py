"""Tests for ipc.events: emit / log / parse_command."""
from __future__ import annotations

import json

import pytest

from ipc.events import emit, log, parse_command


class TestEmit:
    def test_writes_one_ndjson_line(self, capsys: pytest.CaptureFixture[str]) -> None:
        emit("wake", score=0.93)
        captured = capsys.readouterr()
        assert captured.out == json.dumps({"event": "wake", "score": 0.93}) + "\n"

    def test_event_name_is_included_in_payload(self, capsys: pytest.CaptureFixture[str]) -> None:
        emit("ready")
        captured = capsys.readouterr()
        assert json.loads(captured.out)["event"] == "ready"

    def test_preserves_non_ascii_text_unescaped(self, capsys: pytest.CaptureFixture[str]) -> None:
        emit("transcript", text="olá")
        captured = capsys.readouterr()
        assert "olá" in captured.out

    def test_ends_with_a_single_newline(self, capsys: pytest.CaptureFixture[str]) -> None:
        emit("ready")
        captured = capsys.readouterr()
        assert captured.out.endswith("\n")
        assert "\n" not in captured.out[:-1]


class TestLog:
    def test_prefixes_message_with_hash_marker(self, capsys: pytest.CaptureFixture[str]) -> None:
        log("loading models")
        captured = capsys.readouterr()
        assert captured.out == "# loading models\n"


class TestParseCommand:
    def test_returns_dict_for_valid_json(self) -> None:
        assert parse_command('{"action":"speak","text":"oi"}\n') == {"action": "speak", "text": "oi"}

    def test_returns_none_for_blank_line(self) -> None:
        assert parse_command("\n") is None

    def test_returns_none_for_whitespace_only(self) -> None:
        assert parse_command("   \t  \n") is None

    def test_returns_none_for_comment_line(self) -> None:
        assert parse_command("# loading models\n") is None

    def test_returns_none_for_malformed_json(self) -> None:
        assert parse_command("not json\n") is None

    def test_strips_surrounding_whitespace_before_parsing(self) -> None:
        assert parse_command('   {"action":"interrupt"}   \n') == {"action": "interrupt"}
