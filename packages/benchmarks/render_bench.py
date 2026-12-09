# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27", "websockets>=12"]
# ///
"""3D rendering benchmark for the ToothViz viewer (requirement: median frame
time <= 33 ms and >= 95% of frames within 50 ms while rotating the 3D view).

The script attaches to a running ToothViz window over the Chrome DevTools
Protocol, opens a scan in the viewer, drags the 3D render tile with synthetic
mouse events (the same path as a real left-button drag, including the reduced
pixel ratio during interaction) and records the interval between animation
frames in the page.

Start the app with remote debugging first (see README.md), for example:

    cd packages/application/frontend && npm run build
    cd ../desktop
    TOOTH_SERVE_FRONTEND=1 npx electron-vite preview -- --remote-debugging-port=9222

then, from the repository root:

    uv run packages/benchmarks/render_bench.py --study-name ToothFairy3F_051

Keep the window visible and in front while it runs: Chromium throttles
animation frames of hidden windows.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from benchlib.common import SetupError, default_output_dir, settings_for_report
from benchlib.render.frame_stats import FrameLimits, passes
from benchlib.render.measure import CURRENT_LAYOUT, DragSettings, measure_layout
from benchlib.render.report import print_summary, save_results
from benchlib.render.viewer import connected_viewer

DEFAULT_LAYOUTS = ["Multiplanar", "3D Render"]  # the default layout, and the worst case


def main() -> int:
    args = parse_args()
    try:
        return asyncio.run(run(args))
    except SetupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


async def run(args: argparse.Namespace) -> int:
    drag = DragSettings(
        seconds=args.seconds,
        repeats=args.repeats,
        warmup_seconds=args.warmup_seconds,
        events_per_s=args.event_rate,
    )
    limits = FrameLimits(median_ms=args.median_limit_ms, frame_ms=args.p95_limit_ms)

    async with connected_viewer(args.port) as viewer:
        study_id = args.study_id
        if study_id is None and args.study_name is not None:
            study_id = await viewer.find_study_id(args.study_name)
        if study_id is not None:
            await viewer.open_study(study_id, args.load_timeout)
        await viewer.wait_until_scan_loaded(args.load_timeout)

        gpu = await viewer.gl_info()
        browser = await viewer.browser_version()
        print(f"GPU: {gpu}\nBrowser: {browser}")

        results = []
        for layout in args.layouts:
            results.append(await measure_layout(viewer, layout, drag, limits))

    print_summary(results)
    out_dir = args.out or default_output_dir()
    save_results(out_dir, gpu, browser, settings_for_report(args), results)
    return 0 if all(passes(result["pooled"]) for result in results) else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--port", type=int, default=9222, help="remote debugging port (default 9222)"
    )

    scan = parser.add_argument_group("scan (default: the one already open in the viewer)")
    scan.add_argument("--study-name", help="open the study with this name before measuring")
    scan.add_argument("--study-id", help="open the study with this id before measuring")
    scan.add_argument("--load-timeout", type=float, default=180, help="s")

    drag = parser.add_argument_group("drag")
    drag.add_argument(
        "--layouts", nargs="+", default=DEFAULT_LAYOUTS,
        help=f"slice-type button labels to measure, or '{CURRENT_LAYOUT}' "
             "(default: Multiplanar, the default layout, and 3D Render, the worst case)",
    )  # fmt: skip
    drag.add_argument("--seconds", type=float, default=10, help="length of one recorded drag")
    drag.add_argument("--repeats", type=int, default=3, help="recorded drags per layout")
    drag.add_argument("--warmup-seconds", type=float, default=2)
    drag.add_argument("--event-rate", type=float, default=125, help="mouse events per second")

    limits = parser.add_argument_group("pass/fail limits")
    limits.add_argument("--median-limit-ms", type=float, default=33)
    limits.add_argument(
        "--p95-limit-ms", type=float, default=50,
        help="frame time that at least 95%% of frames must meet",
    )  # fmt: skip

    parser.add_argument("--out", type=Path, help="output directory (default: results/<timestamp>)")
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(main())
