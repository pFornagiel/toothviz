"""Step durations and progress gaps, computed from a job's WebSocket frames."""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise

from ..common import percentile
from .api import Frame


@dataclass
class ProgressAnalysis:
    step_durations_s: dict[str, float] = field(default_factory=dict)
    max_gap_s: float = 0.0
    p95_gap_s: float = 0.0
    # Longest gap per "<step>:<event>" of the frame that ended it, see max_gap_by_step().
    max_gap_by_step_s: dict[str, float] = field(default_factory=dict)


def analyse_progress(frames: list[Frame]) -> ProgressAnalysis:
    gaps = progress_gaps(frames)
    return ProgressAnalysis(
        step_durations_s=step_durations(frames),
        max_gap_s=round(max(gaps), 2) if gaps else 0.0,
        p95_gap_s=round(percentile(gaps, 95), 2) if gaps else 0.0,
        max_gap_by_step_s=max_gap_by_step(frames, gaps),
    )


def step_durations(frames: list[Frame]) -> dict[str, float]:
    """Seconds from each step's first ``step_started`` to its ``step_completed``."""
    started_at: dict[str, float] = {}
    durations: dict[str, float] = {}
    for frame in frames:
        if not frame.step:
            continue
        if frame.event == "step_started":
            started_at.setdefault(frame.step, frame.t_s)
        elif frame.event == "step_completed" and frame.step in started_at:
            durations[frame.step] = round(frame.t_s - started_at[frame.step], 2)
    return durations


def progress_gaps(frames: list[Frame]) -> list[float]:
    """Time between consecutive frames, ``gaps[i]`` ending at ``frames[i]``.

    The first gap starts at t=0, when the finalize request was sent: the user
    waits for the first frame too.
    """
    times = [0.0] + [frame.t_s for frame in frames]
    return [later - earlier for earlier, later in pairwise(times)]


def max_gap_by_step(frames: list[Frame], gaps: list[float]) -> dict[str, float]:
    """Longest gap for each kind of frame that ended it, keyed ``"<step>:<event>"``.

    For example ``segment_nifti:step_completed`` is the time from the last
    progress frame to the end of the step (post-processing and saving the
    mask). Frames without a step, such as ``pipeline_completed``, take the step
    of the frame before them.
    """
    longest: dict[str, float] = {}
    step = "job"
    for gap, frame in zip(gaps, frames, strict=True):
        step = frame.step or step
        key = f"{step}:{frame.event}"
        longest[key] = round(max(longest.get(key, 0.0), gap), 2)
    return longest
