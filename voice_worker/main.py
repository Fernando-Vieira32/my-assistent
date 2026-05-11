"""Voice worker — Phase 1 placeholder.

Long-running Python subprocess that the Ruby `VoiceListener` spawns to
handle the local audio pipeline (wake-word detection, VAD, STT, TTS).
Communicates with Ruby over stdin/stdout using one JSON object per line
(NDJSON).

This Phase 1 build is a placeholder: it emits a single `ready` event and
then waits for stdin to close (or a `shutdown` command). Real audio
handling lands in Phase 2 onward — see
`docs/plans/2026-05-11-feat-voice-mode-jarvis-plan.md`.

Run standalone for debugging:

    voice_worker/venv/bin/python -u voice_worker/main.py
"""
from __future__ import annotations

import json
import sys
from typing import Any


def emit(event: str, **payload: Any) -> None:
    """Emit one NDJSON event to stdout with a guaranteed flush."""
    line = json.dumps({"event": event, **payload}, ensure_ascii=False)
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def parse_command(line: str) -> dict[str, Any] | None:
    """Parse one NDJSON command line, ignoring blanks and log markers."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None


def main() -> int:
    emit("ready", stt="placeholder", tts="placeholder", wake="placeholder")
    for line in sys.stdin:
        cmd = parse_command(line)
        if cmd is None:
            continue
        if cmd.get("action") == "shutdown":
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
