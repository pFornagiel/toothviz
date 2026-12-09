"""Frame-time statistics, checked against the rendering requirement."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from itertools import pairwise

from ..common import percentile

# The requirement: at least this share of frames within FrameLimits.frame_ms.
REQUIRED_SHARE_PCT = 95


@dataclass(frozen=True)
class FrameLimits:
    median_ms: float
    frame_ms: float


def frame_intervals(timestamps_ms: list[float]) -> list[float]:
    return [later - earlier for earlier, later in pairwise(timestamps_ms)]


def interval_stats(intervals_ms: list[float], limits: FrameLimits) -> dict:
    """Statistics of a list of frame intervals; also used for all drags pooled."""
    if not intervals_ms:
        return {"frames": 0, "median_ok": False, "p95_ok": False}
    duration_s = sum(intervals_ms) / 1000
    median_ms = statistics.median(intervals_ms)
    within_limit = sum(interval <= limits.frame_ms for interval in intervals_ms)
    share_within_limit_pct = 100 * within_limit / len(intervals_ms)
    return {
        "frames": len(intervals_ms),
        "duration_s": round(duration_s, 2),
        "fps": round(len(intervals_ms) / duration_s, 1),
        "median_ms": round(median_ms, 2),
        "p95_ms": round(percentile(intervals_ms, 95), 2),
        "p99_ms": round(percentile(intervals_ms, 99), 2),
        "max_ms": round(max(intervals_ms), 2),
        "frame_limit_ms": limits.frame_ms,
        "share_within_limit_pct": round(share_within_limit_pct, 1),
        "median_ok": median_ms <= limits.median_ms,
        "p95_ok": share_within_limit_pct >= REQUIRED_SHARE_PCT,
    }


def draw_stats(draw_durations_ms: list[float]) -> dict:
    """``draw_calls`` confirms the scene was redrawn; the CPU time leaves out the GPU."""
    return {
        "draw_calls": len(draw_durations_ms),
        "median_draw_cpu_ms": (
            round(statistics.median(draw_durations_ms), 2) if draw_durations_ms else None
        ),
    }


def passes(stats: dict) -> bool:
    return stats["median_ok"] and stats["p95_ok"]
