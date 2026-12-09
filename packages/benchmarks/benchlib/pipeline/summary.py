"""Per-scan summary of the runs, checked against the requirement limits."""

from __future__ import annotations

import statistics
from dataclasses import dataclass

from .run import RunResult


@dataclass(frozen=True)
class Limits:
    latency_s: float
    memory_gb: float
    progress_gap_s: float


def summarise(results: list[RunResult], limits: Limits) -> list[dict]:
    """One row per scan label, in the order the scans were run."""
    labels = dict.fromkeys(result.scan for result in results)
    return [
        summarise_scan(label, [r for r in results if r.scan == label], limits) for label in labels
    ]


def summarise_scan(label: str, runs: list[RunResult], limits: Limits) -> dict:
    """Latency figures come from warm runs; the pass/fail checks include the cold run too."""
    completed = [run for run in runs if run.completed]
    if not completed:
        return {"scan": label, "runs_ok": 0}
    # With a single run there may be only the cold one; then it stands in for the warm runs.
    warm = [run for run in completed if not run.cold] or completed

    warm_times = [run.processing_s for run in warm]
    slowest = max(run.processing_s for run in completed)
    peak_rss_mb = max(run.rss_peak_mb for run in completed)
    max_gap_s = max(run.max_progress_gap_s for run in completed)
    cold_run = next((run for run in completed if run.cold), None)

    row = {
        "scan": label,
        "runs_ok": len(completed),
        "cold_processing_s": cold_run.processing_s if cold_run else None,
        "median_processing_s": round(statistics.median(warm_times), 1),
        "max_processing_s": round(max(warm_times), 1),
        "latency_ok": slowest <= limits.latency_s,
        "peak_rss_mb": peak_rss_mb,
        "memory_ok": peak_rss_mb <= limits.memory_gb * 1024,
        "peak_growth_pct": round(_percent_change(warm[0].rss_peak_mb, warm[-1].rss_peak_mb), 1),
        "max_progress_gap_s": max_gap_s,
        "progress_ok": max_gap_s <= limits.progress_gap_s,
    }
    row.update(_median_step_durations(warm))
    return row


def _median_step_durations(runs: list[RunResult]) -> dict[str, float]:
    steps = sorted({step for run in runs for step in run.step_durations_s})
    return {
        f"median_{step}_s": round(
            statistics.median(run.step_durations_s.get(step, 0) for run in runs), 1
        )
        for step in steps
    }


def _percent_change(first: float, last: float) -> float:
    return (last - first) / first * 100 if first else 0.0
