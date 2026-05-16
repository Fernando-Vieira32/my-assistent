"""Smoke test: pytest configuration loads and worker modules import.

If this fails, the test infrastructure itself is broken — fix it before
investigating any other test failure.
"""
from __future__ import annotations


def test_worker_root_on_sys_path() -> None:
    import state.followup_window  # noqa: F401 — import-only check
    import ipc.events  # noqa: F401 — import-only check
