"""Console output and the result file of the render benchmark."""

from __future__ import annotations

from pathlib import Path

from ..common import write_json


def print_drag_line(layout: str, run: int, stats: dict) -> None:
    if not stats["frames"]:
        print(f"  [{layout}] run {run + 1}: no frames recorded", flush=True)
        return
    print(
        f"  [{layout}] run {run + 1}: median {stats['median_ms']} ms, p95 {stats['p95_ms']} ms, "
        f"{stats['share_within_limit_pct']}% <= {stats['frame_limit_ms']:g} ms, {stats['fps']} fps",
        flush=True,
    )


def print_summary(results: list[dict]) -> None:
    print("\nSummary (all runs pooled):")
    for result in results:
        print(f"  {result['layout']:<12} {_setup(result)}: {_pooled_outcome(result['pooled'])}")


def _setup(result: dict) -> str:
    viewer = result["viewer"]
    tile_pct = round(result["render_tile"]["fractionOfCanvas"] * 100)
    return (
        f"canvas {viewer['canvasCss']} @ {viewer['devicePixelRatio']}x, "
        f"render tile {tile_pct}% of canvas"
    )


def _pooled_outcome(pooled: dict) -> str:
    if not pooled["frames"]:
        return "no frames recorded (FAIL)"
    return (
        f"median {pooled['median_ms']} ms ({_verdict(pooled['median_ok'])}), "
        f"{pooled['share_within_limit_pct']}% <= {pooled['frame_limit_ms']:g} ms "
        f"({_verdict(pooled['p95_ok'])})"
    )


def _verdict(ok: bool) -> str:
    return "OK" if ok else "FAIL"


def save_results(
    out_dir: Path, gpu: dict | None, browser: str | None, settings: dict, results: list[dict]
) -> None:
    path = out_dir / "render.json"
    write_json(path, {"gpu": gpu, "browser": browser, "settings": settings, "results": results})
    print(f"\nResults written to {path}")
