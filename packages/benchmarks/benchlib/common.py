"""Helpers used by both benchmarks."""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Iterable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"


class SetupError(Exception):
    """A problem the person running the benchmark can fix; reported without a traceback."""


def percentile(values: Sequence[float], q: float) -> float:
    """The q-th percentile (0..100), interpolating linearly between ranks.

    Same definition as numpy's default. Returns NaN for an empty sequence.
    """
    if not values:
        return math.nan
    ordered = sorted(values)
    rank = (len(ordered) - 1) * q / 100
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (rank - lower)


def default_output_dir() -> Path:
    """``results/<timestamp>`` next to the scripts (ignored by git)."""
    return RESULTS_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")


def settings_for_report(args: argparse.Namespace, exclude: Iterable[str] = ()) -> dict[str, str]:
    """The command-line settings as strings, for the ``settings`` block of a result file."""
    skipped = set(exclude)
    return {name: str(value) for name, value in vars(args).items() if name not in skipped}


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))
