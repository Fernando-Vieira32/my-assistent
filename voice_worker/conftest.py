"""Root conftest for voice_worker tests.

Adds the worker package directory to ``sys.path`` so production
imports like ``from state.followup_window import FollowupWindow`` resolve
identically under pytest as under the worker entry point (``main.py``).
"""
from __future__ import annotations

import sys
from pathlib import Path

WORKER_ROOT = Path(__file__).resolve().parent
if str(WORKER_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKER_ROOT))
