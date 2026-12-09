"""The backend under test: either one this script starts, or one already running."""

from __future__ import annotations

import contextlib
import os
import platform
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import psutil

from ..common import SetupError
from .machine import REPO_ROOT

APPLICATION_DIR = REPO_ROOT / "packages" / "application"
HOST = "127.0.0.1"
STARTUP_TIMEOUT_S = 120.0
HEALTH_POLL_INTERVAL_S = 0.25
SHUTDOWN_GRACE_S = 10.0


@dataclass(frozen=True)
class BackendTarget:
    """Where to send requests, and which process tree to sample for memory."""

    url: str
    pid: int

    @property
    def ws_url(self) -> str:
        return "ws" + self.url.removeprefix("http")


@contextlib.contextmanager
def started_backend(log_path: Path, model: str | None = None) -> Iterator[BackendTarget]:
    """Start ``uvicorn backend.app:app`` with an empty temporary data directory.

    The backend is started the same way the Electron shell starts it. It is
    stopped, and the data directory removed, when the block exits.
    """
    with tempfile.TemporaryDirectory(prefix="toothviz-bench-", ignore_cleanup_errors=True) as tmp:
        port = _free_port()
        url = f"http://{HOST}:{port}"
        print(f"Starting backend on {url} (data in {tmp}) ...")

        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("w") as log:
            process = subprocess.Popen(
                ["uv", "run", "uvicorn", "backend.app:app", "--host", HOST, "--port", str(port)],
                cwd=APPLICATION_DIR,
                env=_backend_env(Path(tmp) / "data", port, model),
                stdout=log,
                stderr=subprocess.STDOUT,
                shell=platform.system() == "Windows",  # lets Windows find uv on PATH
            )
            try:
                _wait_until_healthy(url, process, log_path)
                yield BackendTarget(url=url, pid=process.pid)
            finally:
                _stop_process_tree(process.pid)


def _backend_env(data_root: Path, port: int, model: str | None) -> dict[str, str]:
    env = {
        **os.environ,
        "TOOTH_DATA_ROOT": str(data_root),
        "TOOTH_SERVE_FRONTEND": "0",
        "TOOTH_BACKEND_HOST": HOST,
        "TOOTH_BACKEND_PORT": str(port),
    }
    if model:
        env["TOOTH_MODEL"] = model
    return env


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def _wait_until_healthy(url: str, process: subprocess.Popen, log_path: Path) -> None:
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise SetupError(f"backend exited early, see {log_path}")
        try:
            if httpx.get(f"{url}/storage/health", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass  # not listening yet
        time.sleep(HEALTH_POLL_INTERVAL_S)
    raise SetupError(f"backend not ready after {STARTUP_TIMEOUT_S:.0f} s, see {log_path}")


def _stop_process_tree(root_pid: int) -> None:
    """Terminate the process and its workers; kill whatever is left after a grace period."""
    try:
        root = psutil.Process(root_pid)
        processes = root.children(recursive=True) + [root]
    except psutil.NoSuchProcess:
        return
    for process in processes:
        with contextlib.suppress(psutil.NoSuchProcess):
            process.terminate()
    _, still_alive = psutil.wait_procs(processes, timeout=SHUTDOWN_GRACE_S)
    for process in still_alive:
        with contextlib.suppress(psutil.NoSuchProcess):
            process.kill()
