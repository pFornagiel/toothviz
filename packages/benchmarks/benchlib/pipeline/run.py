"""One benchmark run: upload a scan to a new study, segment it, measure, delete the study."""

from __future__ import annotations

import asyncio
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

from .api import StorageApi, watch_job
from .backend import BackendTarget
from .memory import MemorySampler, measure_tree_memory, to_mb
from .progress import analyse_progress

HTTP_TIMEOUT_S = 600
# Pause before the baseline and after the job, so memory reflects an idle backend.
SETTLE_S = 1.0


@dataclass(frozen=True)
class Scan:
    label: str
    path: Path


@dataclass(frozen=True)
class RunSettings:
    sample_interval_s: float
    timeout_s: float
    keep_studies: bool


@dataclass
class RunResult:
    scan: str
    run: int
    cold: bool  # includes starting the worker process and loading the model
    status: str = "unknown"  # completed, failed, cancelled or error
    error: str | None = None
    file_mb: float = 0.0
    upload_s: float = 0.0
    processing_s: float = 0.0  # finalize request -> last frame (pipeline_completed)
    step_durations_s: dict[str, float] = field(default_factory=dict)
    max_progress_gap_s: float = 0.0
    p95_progress_gap_s: float = 0.0
    max_gap_by_step_s: dict[str, float] = field(default_factory=dict)
    frames: int = 0
    rss_before_mb: float = 0.0
    rss_peak_mb: float = 0.0
    rss_after_mb: float = 0.0
    peak_breakdown_mb: dict[str, float] = field(default_factory=dict)
    frame_log: list[dict] = field(default_factory=list)
    memory_samples: list[tuple[float, int]] = field(default_factory=list)

    @property
    def completed(self) -> bool:
        return self.status == "completed"


def run_once(
    backend: BackendTarget, scan: Scan, run: int, cold: bool, settings: RunSettings
) -> RunResult:
    """Never raises for a failed run: the error is recorded and the other runs go on."""
    result = RunResult(scan=scan.label, run=run, cold=cold)
    result.file_mb = round(scan.path.stat().st_size / 1e6, 1)

    with httpx.Client(base_url=backend.url, timeout=HTTP_TIMEOUT_S) as client:
        api = StorageApi(client)
        study_id = api.create_study(f"bench-{scan.label}-{run}")
        try:
            _measure(api, study_id, backend, scan, settings, result)
        except Exception as exc:
            result.status = "error"
            result.error = repr(exc)
        finally:
            if not settings.keep_studies:
                api.delete_study(study_id)
    return result


def _measure(
    api: StorageApi,
    study_id: str,
    backend: BackendTarget,
    scan: Scan,
    settings: RunSettings,
    result: RunResult,
) -> None:
    """Fill ``result`` step by step, so a failure keeps whatever was measured before it."""
    upload_started = time.monotonic()
    upload_id = api.upload(study_id, scan.path)
    result.upload_s = round(time.monotonic() - upload_started, 2)

    time.sleep(SETTLE_S)
    result.rss_before_mb = to_mb(measure_tree_memory(backend.pid).total_bytes)

    with MemorySampler(backend.pid, settings.sample_interval_s) as memory:
        finalize_sent = time.monotonic()
        job_id = api.finalize_and_segment(upload_id, expected_size=scan.path.stat().st_size)
        frames = asyncio.run(watch_job(backend.ws_url, job_id, finalize_sent, settings.timeout_s))

    last = frames[-1]
    result.processing_s = round(last.t_s, 2)
    result.status = last.event.removeprefix("pipeline_")
    result.error = last.error

    result.rss_peak_mb = to_mb(memory.peak.total_bytes)
    result.peak_breakdown_mb = {
        process: to_mb(rss) for process, rss in memory.peak.bytes_by_process.items()
    }
    result.memory_samples = memory.samples

    progress = analyse_progress(frames)
    result.frames = len(frames)
    result.frame_log = [asdict(frame) for frame in frames]
    result.step_durations_s = progress.step_durations_s
    result.max_progress_gap_s = progress.max_gap_s
    result.p95_progress_gap_s = progress.p95_gap_s
    result.max_gap_by_step_s = progress.max_gap_by_step_s

    time.sleep(SETTLE_S)
    result.rss_after_mb = to_mb(measure_tree_memory(backend.pid).total_bytes)
