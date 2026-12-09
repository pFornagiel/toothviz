"""Description of the machine the benchmark ran on, for the ``machine`` block."""

from __future__ import annotations

import platform
import subprocess
from pathlib import Path

import psutil

REPO_ROOT = Path(__file__).resolve().parents[4]


def machine_info() -> dict:
    return {
        "cpu": cpu_name(),
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(logical=True),
        "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "os": f"{platform.system()} {platform.release()} ({platform.platform()})",
        "python": platform.python_version(),
        "git_commit": git_commit(),
    }


def cpu_name() -> str:
    """Marketing name of the CPU, e.g. "Apple M2 Pro". Falls back to ``platform.processor()``."""
    readers = {"Darwin": _cpu_name_macos, "Linux": _cpu_name_linux, "Windows": _cpu_name_windows}
    reader = readers.get(platform.system())
    try:
        name = reader() if reader else None
    except (OSError, subprocess.SubprocessError):
        name = None
    return name or platform.processor() or "unknown"


def _cpu_name_macos() -> str:
    return subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()


def _cpu_name_linux() -> str | None:
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()
    return None


def _cpu_name_windows() -> str:
    import winreg  # Windows only

    key = winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
    )
    return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()


def git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"
