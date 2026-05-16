"""JSON event/command framing over stdio (NDJSON).

Single responsibility: write events to stdout as one JSON object per line
with a guaranteed flush, parse incoming command lines from stdin, and emit
log lines prefixed with `# ` so the Ruby side can ignore them when reading
the event stream.
"""
from __future__ import annotations

import json
import sys
from typing import Any


def emit(event: str, **payload: Any) -> None:
    """Write one NDJSON event line to stdout and flush immediately."""
    line = json.dumps({"event": event, **payload}, ensure_ascii=False)
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def log(message: str) -> None:
    """Write a `# `-prefixed log line (Ruby drops these from the event stream)."""
    sys.stdout.write(f"# {message}\n")
    sys.stdout.flush()


def parse_command(line: str) -> dict[str, Any] | None:
    """Parse one NDJSON command line. Returns None for blanks, comments, or invalid JSON."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return None
