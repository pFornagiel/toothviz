"""Progress reporting shared by the worker functions."""

from __future__ import annotations


def emit_progress(progress_queue, value: float) -> None:
    """Report step progress in [0, 1]; a lost queue must never fail the work itself."""
    if progress_queue is None:
        return
    try:
        progress_queue.put(float(value))
    except Exception:
        pass
