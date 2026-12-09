# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27", "websockets>=12", "psutil>=5.9"]
# ///
"""Backend benchmark for the nonfunctional requirements of ToothViz.

For every scan and repetition it creates a study, uploads the file through the
public API (exactly as the frontend does), runs segmentation, and records:

* end-to-end processing time, from the finalize request to ``pipeline_completed``
  (requirement: inference latency <= 5 min),
* the duration of each pipeline step (DICOM conversion, segmentation),
* peak RSS of the whole backend process tree, workers included
  (requirement: peak memory, no growth over consecutive scans),
* the gaps between consecutive WebSocket progress frames
  (requirement: progress reported at least every N seconds).

By default it starts its own backend with an empty, temporary data directory,
so the user's scans are never touched. Run from the repository root:

    uv run packages/benchmarks/pipeline_bench.py \\
        --scan typical=~/Downloads/ToothFairy3F_051/ToothFairy3F_051_ct.nii.gz \\
        --scan large="~/Downloads/Przykladowy DICOM.zip" --repeats 5

See packages/benchmarks/README.md for details.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from collections.abc import Iterator
from contextlib import AbstractContextManager
from pathlib import Path

from benchlib.common import SetupError, default_output_dir, settings_for_report
from benchlib.pipeline.api import upload_kind
from benchlib.pipeline.backend import BackendTarget, started_backend
from benchlib.pipeline.machine import machine_info
from benchlib.pipeline.report import print_progress_line, print_report, save_results
from benchlib.pipeline.run import RunResult, RunSettings, Scan, run_once
from benchlib.pipeline.summary import Limits, summarise


def main() -> int:
    args = parse_args()
    out_dir = args.out or default_output_dir()
    settings = RunSettings(
        sample_interval_s=args.sample_interval,
        timeout_s=args.timeout,
        keep_studies=args.keep_studies,
    )
    limits = Limits(
        latency_s=args.latency_limit_s,
        memory_gb=args.memory_limit_gb,
        progress_gap_s=args.progress_limit_s,
    )
    machine = machine_info()

    results: list[RunResult] = []
    with backend_under_test(args, out_dir) as backend:
        try:
            for result in run_all(backend, args.scan, args.repeats, args.warmup, settings):
                results.append(result)
        except KeyboardInterrupt:
            print("Interrupted, saving what was measured.")

    summary = summarise(results, limits)
    print_report(machine, results, summary)
    if results:
        # The scan paths stay out of the result files; each run carries its scan label.
        report_settings = settings_for_report(args, exclude={"scan"})
        save_results(out_dir, machine, report_settings, results, summary)
    return 0 if results and all(result.completed for result in results) else 1


def backend_under_test(
    args: argparse.Namespace, out_dir: Path
) -> AbstractContextManager[BackendTarget]:
    if args.backend_url:
        running = BackendTarget(url=args.backend_url.rstrip("/"), pid=args.backend_pid)
        return contextlib.nullcontext(running)
    return started_backend(log_path=out_dir / "backend.log", model=args.model)


def run_all(
    backend: BackendTarget, scans: list[Scan], repeats: int, warmup: bool, settings: RunSettings
) -> Iterator[RunResult]:
    """Run every scan ``repeats`` times, yielding each result as soon as it is measured."""
    if warmup:
        print(f"Warm-up run with {scans[0].label} ...")
        run_once(backend, scans[0], run=-1, cold=True, settings=settings)  # not recorded

    # Only the backend's first job starts the worker process and loads the model.
    cold = not warmup
    for scan in scans:
        for run in range(repeats):
            print(f"[{scan.label}] run {run + 1}/{repeats} ...", flush=True)
            result = run_once(backend, scan, run, cold, settings)
            cold = False
            print_progress_line(result)
            yield result


def parse_scan(value: str) -> Scan:
    """``[label=]path``. Without a label, the file name up to its first dot is used."""
    label, has_label, path_text = value.partition("=")
    if not has_label:
        label, path_text = "", value
    path = Path(path_text).expanduser().resolve()
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"scan file not found: {path}")
    try:
        upload_kind(path)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
    return Scan(label=label or path.name.split(".")[0], path=path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--scan", type=parse_scan, action="append", required=True,
        help="[label=]path to a .nii/.nii.gz scan or a DICOM .zip; repeatable",
    )  # fmt: skip
    parser.add_argument("--repeats", type=int, default=3, help="runs per scan (default 3)")
    parser.add_argument(
        "--warmup", action="store_true",
        help="do one unrecorded run first, so no recorded run is cold",
    )  # fmt: skip

    backend = parser.add_argument_group("backend")
    backend.add_argument("--backend-url", help="use a running backend instead of starting one")
    backend.add_argument(
        "--backend-pid", type=int,
        help="PID of that backend (memory is sampled over its process tree)",
    )  # fmt: skip
    backend.add_argument(
        "--model", help="TOOTH_MODEL for the started backend (default: app default)"
    )
    backend.add_argument(
        "--keep-studies", action="store_true", help="do not delete the benchmark studies"
    )

    measurement = parser.add_argument_group("measurement")
    measurement.add_argument(
        "--sample-interval", type=float, default=0.1, help="memory sampling period, s"
    )
    measurement.add_argument("--timeout", type=float, default=1800, help="per-run timeout, s")

    limits = parser.add_argument_group("pass/fail limits")
    limits.add_argument("--latency-limit-s", type=float, default=300)
    limits.add_argument("--memory-limit-gb", type=float, default=16)
    limits.add_argument("--progress-limit-s", type=float, default=5)

    parser.add_argument("--out", type=Path, help="output directory (default: results/<timestamp>)")

    args = parser.parse_args()
    if bool(args.backend_url) != bool(args.backend_pid):
        parser.error("--backend-url and --backend-pid go together")
    return args


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SetupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
