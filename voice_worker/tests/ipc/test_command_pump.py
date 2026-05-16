"""Tests for ipc.command_pump.CommandPump."""
from __future__ import annotations

import io
import time
from typing import Any

import pytest

from ipc.command_pump import CommandPump


def consume(pump: CommandPump, timeout: float = 1.0) -> dict[str, Any] | None:
    """Block (via short polls) until ``pump.next()`` yields a command
    or ``timeout`` elapses. Uses only the public API so tests don't
    depend on internal queue state."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cmd = pump.next()
        if cmd is not None:
            return cmd
        time.sleep(0.005)
    return None


@pytest.fixture
def stream() -> io.StringIO:
    return io.StringIO()


class TestStart:
    def test_returns_none_before_start(self, stream: io.StringIO) -> None:
        pump = CommandPump(stream=stream)
        assert pump.next() is None

    def test_is_idempotent(self, stream: io.StringIO) -> None:
        pump = CommandPump(stream=stream)
        pump.start()
        # Reach into _thread (no public accessor): verify start() didn't
        # spawn a second reader on the same stdin stream.
        first = pump._thread
        pump.start()
        assert pump._thread is first


class TestNext:
    def test_returns_parsed_commands_in_order(self) -> None:
        stream = io.StringIO('{"action":"speak","text":"a"}\n{"action":"interrupt"}\n')
        pump = CommandPump(stream=stream)
        pump.start()
        assert consume(pump) == {"action": "speak", "text": "a"}
        assert consume(pump) == {"action": "interrupt"}

    def test_skips_lines_the_parser_rejects(self) -> None:
        stream = io.StringIO('# comment\n\n{"action":"speak","text":"oi"}\n')
        pump = CommandPump(stream=stream)
        pump.start()
        assert consume(pump) == {"action": "speak", "text": "oi"}


class TestEofBehaviour:
    def test_injects_shutdown_command_when_stream_closes(self, stream: io.StringIO) -> None:
        pump = CommandPump(stream=stream)
        pump.start()
        assert consume(pump) == {"action": "shutdown"}

    def test_drains_remaining_lines_before_injecting_shutdown(self) -> None:
        stream = io.StringIO('{"action":"speak","text":"oi"}\n')
        pump = CommandPump(stream=stream)
        pump.start()
        assert consume(pump) == {"action": "speak", "text": "oi"}
        assert consume(pump) == {"action": "shutdown"}

    def test_returns_none_after_synthetic_shutdown_consumed(self, stream: io.StringIO) -> None:
        pump = CommandPump(stream=stream)
        pump.start()
        consume(pump)  # the shutdown sentinel
        assert pump.next() is None


class TestCustomParser:
    def test_receives_each_raw_line(self) -> None:
        stream = io.StringIO("first\nsecond\n")
        parser_calls: list[str] = []

        def fake_parser(line: str) -> dict | None:
            parser_calls.append(line)
            return {"raw": line.strip()}

        pump = CommandPump(stream=stream, parser=fake_parser)
        pump.start()
        assert consume(pump) == {"raw": "first"}
        assert consume(pump) == {"raw": "second"}
        assert parser_calls == ["first\n", "second\n"]


class TestStop:
    def test_is_a_no_op(self, stream: io.StringIO) -> None:
        pump = CommandPump(stream=stream)
        pump.start()
        pump.stop()  # documented no-op; must not raise


class TestThreadIsDaemonized:
    def test_daemon_flag_is_set(self, stream: io.StringIO) -> None:
        pump = CommandPump(stream=stream)
        pump.start()
        # daemon=True is a process-lifecycle invariant: without it, the
        # stdin reader would block process exit forever. No public API
        # exposes this, so the test inspects the thread directly.
        assert pump._thread is not None
        assert pump._thread.daemon is True
