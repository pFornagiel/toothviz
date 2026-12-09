"""Resident memory of the backend's process tree (server plus worker processes)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import psutil

BYTES_PER_MB = 2**20


def to_mb(n_bytes: int) -> int:
    return round(n_bytes / BYTES_PER_MB)


@dataclass(frozen=True)
class TreeMemory:
    total_bytes: int = 0
    bytes_by_process: dict[str, int] = field(default_factory=dict)  # "<pid>:<name>" -> RSS


def measure_tree_memory(root_pid: int) -> TreeMemory:
    """RSS of a process and all its descendants. Processes that exit meanwhile are skipped."""
    try:
        root = psutil.Process(root_pid)
        processes = [root] + root.children(recursive=True)
    except psutil.NoSuchProcess:
        return TreeMemory()

    by_process: dict[str, int] = {}
    for process in processes:
        try:
            by_process[f"{process.pid}:{process.name()}"] = process.memory_info().rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return TreeMemory(sum(by_process.values()), by_process)


class MemorySampler:
    """Samples the tree's RSS on a background thread while the ``with`` block runs.

    After the block, ``peak`` is the largest sample and ``samples`` holds
    ``(seconds since start, total bytes)`` pairs.
    """

    def __init__(self, root_pid: int, interval_s: float) -> None:
        self.root_pid = root_pid
        self.interval_s = interval_s
        self.peak = TreeMemory()
        self.samples: list[tuple[float, int]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample_until_stopped, daemon=True)

    def __enter__(self) -> MemorySampler:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._stop.set()
        self._thread.join()

    def _sample_until_stopped(self) -> None:
        started = time.monotonic()
        while not self._stop.is_set():
            memory = measure_tree_memory(self.root_pid)
            self.samples.append((round(time.monotonic() - started, 3), memory.total_bytes))
            if memory.total_bytes > self.peak.total_bytes:
                self.peak = memory
            self._stop.wait(self.interval_s)
