"""Frame-time measurement of one layout: a warm-up drag, then the recorded drags."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from ..common import SetupError
from .drag import drag_in_circles
from .frame_stats import FrameLimits, draw_stats, frame_intervals, interval_stats
from .report import print_drag_line
from .viewer import Viewer

CURRENT_LAYOUT = "current"  # measure whatever layout is shown, without clicking
PAUSE_BETWEEN_DRAGS_S = 1.0


@dataclass(frozen=True)
class DragSettings:
    seconds: float
    repeats: int
    warmup_seconds: float
    events_per_s: float


async def measure_layout(
    viewer: Viewer, layout: str, drag: DragSettings, limits: FrameLimits
) -> dict:
    await viewer.ensure_visible()
    if layout != CURRENT_LAYOUT:
        await viewer.select_layout(layout)
    tile = await viewer.render_tile()
    if not tile:
        raise SetupError(f"no 3D render tile visible in layout {layout!r}")
    viewer_state = await viewer.state()

    await drag_in_circles(viewer.cdp, tile, drag.warmup_seconds, drag.events_per_s)  # not recorded
    await asyncio.sleep(PAUSE_BETWEEN_DRAGS_S)

    runs = []
    for run in range(drag.repeats):
        recorded = await _recorded_drag(viewer, tile, drag, limits)
        print_drag_line(layout, run, recorded["stats"])
        runs.append(recorded)
        await asyncio.sleep(PAUSE_BETWEEN_DRAGS_S)

    all_intervals = [interval for run in runs for interval in run["intervals_ms"]]
    return {
        "layout": layout,
        "render_tile": tile,
        "viewer": viewer_state,
        "pooled": interval_stats(all_intervals, limits),
        "runs": runs,
    }


async def _recorded_drag(
    viewer: Viewer, tile: dict, drag: DragSettings, limits: FrameLimits
) -> dict:
    await viewer.ensure_visible()
    await viewer.start_recording()
    mouse_events = await drag_in_circles(viewer.cdp, tile, drag.seconds, drag.events_per_s)
    recording = await viewer.stop_recording()

    intervals = [round(interval, 3) for interval in frame_intervals(recording.frame_times_ms)]
    stats = {
        **interval_stats(intervals, limits),
        **draw_stats(recording.draw_durations_ms),
        "mouse_events": mouse_events,
    }
    return {"stats": stats, "intervals_ms": intervals}
