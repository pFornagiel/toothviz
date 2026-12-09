# Benchmarks

Scripts that check the performance requirements from the thesis (section
"Nonfunctional requirements") on the reference machine.

| Requirement | Script | What is measured |
|---|---|---|
| Inference latency (≤ 5 min per scan) | `pipeline_bench.py` | Time from the finalize request to `pipeline_completed`: loading, DICOM conversion (for a `.zip`), preprocessing, inference, saving the mask. Each step is also timed separately. |
| Memory usage (≤ 16 GB, no growth) | `pipeline_bench.py` | Peak RSS of the whole backend process tree (server and worker processes), sampled every 100 ms. Repeating the same scan shows whether the peak grows. |
| Progress reporting (at least every N s) | `pipeline_bench.py` | Gaps between consecutive WebSocket frames of a job, counted from the finalize request. |
| 3D rendering (median ≤ 33 ms, ≥ 95% of frames ≤ 50 ms) | `render_bench.py` | Intervals between animation frames while the 3D view is dragged with synthetic mouse events. |

Both scripts are standalone [uv scripts](https://docs.astral.sh/uv/guides/scripts/):
their dependencies are declared at the top of the file and installed on first run.
They talk to the application only through its HTTP, WebSocket and DevTools
interfaces, so they measure the same code paths as a real user.

The shared code lives in `benchlib/`, next to the scripts, and is imported from there
(Python puts a script's folder on its import path):

| Module | Contents |
|---|---|
| `benchlib/common.py` | `percentile`, the results folder, `SetupError` (problems you can fix, printed without a traceback) |
| `benchlib/pipeline/backend.py` | Starting and stopping the backend, or pointing at a running one |
| `benchlib/pipeline/api.py` | Study, upload and finalize calls; the WebSocket `Frame`s of a job |
| `benchlib/pipeline/run.py` | One run: upload, segment, sample memory, collect frames |
| `benchlib/pipeline/memory.py` | RSS of the backend process tree and the background sampler |
| `benchlib/pipeline/progress.py` | Step durations and progress gaps from the frames |
| `benchlib/pipeline/summary.py`, `report.py` | Per-scan summary with pass/fail; console output, JSON and CSV |
| `benchlib/render/cdp.py` | Minimal Chrome DevTools Protocol client |
| `benchlib/render/viewer.py`, `page_helpers.js` | Everything done in the page: opening a scan, layouts, recording frames |
| `benchlib/render/drag.py` | The synthetic mouse drag |
| `benchlib/render/frame_stats.py`, `measure.py`, `report.py` | Frame statistics, the per-layout measurement, output |

Results go to `results/<timestamp>/` (ignored by git). Copy the numbers you need into the
thesis. Never copy scan data or screenshots of real patient scans.

## Pipeline: latency, memory, progress gaps

From the repository root:

```bash
uv run packages/benchmarks/pipeline_bench.py \
    --scan typical=~/Downloads/ToothFairy3F_051/ToothFairy3F_051_ct.nii.gz \
    --scan large="~/Downloads/Przykladowy DICOM.zip" \
    --repeats 5
```

- `--scan [label=]path` accepts `.nii`, `.nii.gz` (uploaded as `nifti_raw`) and DICOM
  `.zip` files (uploaded as `dicom_zip`, so the conversion step runs first). Repeat it
  for each scan.
- The script starts its own backend (`uv run uvicorn backend.app:app`, as the Electron
  shell does) with an empty temporary data directory, and removes it afterwards. Your
  saved scans are not touched.
- The first recorded run is marked as cold: it includes starting the worker process
  and loading the ONNX model. `--warmup` does one unrecorded run first instead.
- To measure an installed app instead, pass `--backend-url http://127.0.0.1:<port>`
  and `--backend-pid <pid of the backend process>`. The benchmark studies are deleted
  after each run unless `--keep-studies` is given.
- Limits used for pass/fail: `--latency-limit-s 300`, `--memory-limit-gb 16`,
  `--progress-limit-s 5`. Change them if the requirements change.

Output: `pipeline.json` (everything, including every WebSocket frame and the memory
samples), `pipeline_runs.csv` (one row per run) and `backend.log`.

In `max_gap_by_step_s`, each gap is labelled with the frame that ended it.
`segment_nifti:step_progress` is mostly the wait before the first batch
(loading, resampling, normalisation); `segment_nifti:step_completed` is the time after
the last batch (post-processing, saving).

## 3D rendering: frame times

1. Build the frontend and start the app with a remote debugging port:

   ```bash
   cd packages/application/frontend && npm run build
   cd ../desktop
   TOOTH_SERVE_FRONTEND=1 npx electron-vite preview -- --remote-debugging-port=9222
   ```

   Use `preview`, not `dev`: dev mode opens DevTools next to the window, which costs
   frame time. An installed app accepts the same flag:
   `ToothViz.exe --remote-debugging-port=9222`.

2. Set the window to the size you want to report (e.g. maximised on a 1920×1080 screen),
   then run from the repository root:

   ```bash
   uv run packages/benchmarks/render_bench.py --study-name "<name of a segmented scan>"
   ```

   An exact name match wins; otherwise the name must match exactly one study partially.
   `--study-id` works too. Without either, the scan already open in the viewer is used.

3. Keep the window in front and uncovered during the run. Chromium throttles animation
   frames of hidden windows, and the script stops if the page is not visible.

By default it measures two layouts: `Multiplanar` (the default layout; the 3D tile is
about a quarter of the canvas) and `3D Render` (the 3D view fills the canvas, the worst
case). For each, it does one 2-second warm-up drag and then three recorded 10-second
drags in circles around the tile centre, at 125 mouse events per second. The drag goes
through the app's own pointer handlers, so the reduced pixel ratio during interaction is
included, as the requirement allows.

`render.json` records the GPU (WebGL renderer string), the canvas size and pixel ratio,
the scan dimensions, the statistics for each drag and for all drags pooled, and every
frame interval.

Notes on interpretation:

- `share_within_limit_pct` is the share of frames within `frame_limit_ms`
  (`--p95-limit-ms`, 50 ms by default); `p95_ok` requires it to be at least 95%.
- Frame intervals are capped by the display's refresh rate (16.7 ms at 60 Hz, 8.3 ms at
  120 Hz). A median at the refresh interval means the renderer keeps up.
- `draw_calls` counts NiiVue `drawScene` calls during the drag, which confirms the scene
  was actually redrawn. `median_draw_cpu_ms` is the CPU side only; GPU time shows up in
  the frame intervals.
- Cost grows with the number of physical pixels and with a higher intensity window
  (bone only), see `notes/other/3d-render-performance-model.md`. Report the window size,
  pixel ratio and display settings together with the numbers.

## Suggested protocol for the thesis

On the reference machine, with the laptop plugged in, other apps closed and the default
power plan:

1. `pipeline_bench.py` with one typical scan and the largest available scan, `--repeats 5`.
   Report the cold run and the median and maximum of the warm runs, the peak memory, the
   peak growth over the runs, and the longest progress gap.
2. `render_bench.py` on the same two scans, after segmentation, with the window maximised.
3. Fill in the CPU and OS of the reference machine table from the `machine` block of
   `pipeline.json`.
