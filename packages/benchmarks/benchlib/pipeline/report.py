"""Console report and result files of the pipeline benchmark."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

from ..common import write_json
from .run import RunResult

CSV_FIELDS = [
    "scan", "run", "cold", "status", "file_mb", "upload_s", "processing_s",
    "rss_before_mb", "rss_peak_mb", "rss_after_mb", "max_progress_gap_s",
    "p95_progress_gap_s", "frames", "step_durations_s", "max_gap_by_step_s", "error",
]  # fmt: skip
CSV_JSON_FIELDS = ("step_durations_s", "max_gap_by_step_s")  # dicts, stored as JSON text


def print_progress_line(result: RunResult) -> None:
    print(
        f"    {result.status}: {result.processing_s}s, peak {result.rss_peak_mb} MB, "
        f"max gap {result.max_progress_gap_s}s",
        flush=True,
    )


def print_report(machine: dict, results: list[RunResult], summary: list[dict]) -> None:
    print("\nMachine:", json.dumps(machine, indent=2))
    _print_runs_table(results)
    print("\nSummary:")
    for row in summary:
        print("  " + ", ".join(f"{key}={value}" for key, value in row.items()))


def _print_runs_table(results: list[RunResult]) -> None:
    print("\nRuns:")
    print(
        f"{'scan':<14}{'run':>4} {'status':<10}{'total s':>9}{'peak MB':>9}{'after MB':>9}"
        f"{'max gap s':>10}  steps"
    )
    for r in results:
        cold_marker = "*" if r.cold else " "
        steps = ", ".join(f"{step}={seconds}s" for step, seconds in r.step_durations_s.items())
        print(
            f"{r.scan:<14}{r.run:>3}{cold_marker} {r.status:<10}{r.processing_s:>9}"
            f"{r.rss_peak_mb:>9}{r.rss_after_mb:>9}{r.max_progress_gap_s:>10}  {steps}"
        )
        if r.error:
            print(f"{'':<19}error: {r.error}")
    print("  (* = cold run: worker process start and model loading included)")


def save_results(
    out_dir: Path, machine: dict, settings: dict, results: list[RunResult], summary: list[dict]
) -> None:
    """Write ``pipeline.json`` (everything) and ``pipeline_runs.csv`` (one row per run)."""
    write_json(
        out_dir / "pipeline.json",
        {
            "machine": machine,
            "settings": settings,
            "summary": summary,
            "runs": [asdict(result) for result in results],
        },
    )
    with (out_dir / "pipeline_runs.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for result in results:
            row = asdict(result)
            for name in CSV_JSON_FIELDS:
                row[name] = json.dumps(row[name])
            writer.writerow(row)
    print(f"\nResults written to {out_dir}")
