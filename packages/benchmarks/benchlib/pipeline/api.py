"""The parts of the backend API the benchmark uses, called the way the frontend calls them."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import websockets

TERMINAL_EVENTS = {"pipeline_completed", "pipeline_failed", "pipeline_cancelled"}


def upload_kind(path: Path) -> str:
    """The upload ``kind`` for a scan file; a DICOM zip makes the pipeline convert it first."""
    name = path.name.lower()
    if name.endswith(".zip"):
        return "dicom_zip"
    if name.endswith((".nii", ".nii.gz")):
        return "nifti_raw"
    raise ValueError(f"unsupported scan file: {path} (expected .nii, .nii.gz or .zip)")


class StorageApi:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def create_study(self, name: str) -> str:
        response = self.client.post("/storage/studies", json={"name": name})
        response.raise_for_status()
        return response.json()["id"]

    def delete_study(self, study_id: str) -> None:
        self.client.delete(f"/storage/studies/{study_id}")

    def upload(self, study_id: str, path: Path) -> str:
        """Upload a scan in the chunk size the server asks for. Returns the upload id."""
        response = self.client.post(
            f"/storage/studies/{study_id}/uploads:begin",
            json={"kind": upload_kind(path), "filename": path.name},
        )
        response.raise_for_status()
        begin = response.json()
        upload_id, chunk_size = begin["upload_id"], begin["chunk_size"]

        with path.open("rb") as file:
            index = 0
            while chunk := file.read(chunk_size):
                self.client.put(
                    f"/storage/uploads/{upload_id}/chunk",
                    params={"index": index},
                    content=chunk,
                    headers={"Content-Type": "application/octet-stream"},
                ).raise_for_status()
                index += 1
        return upload_id

    def finalize_and_segment(self, upload_id: str, expected_size: int) -> str:
        """Finish the upload and start the segmentation pipeline. Returns the job id."""
        response = self.client.post(
            f"/storage/uploads/{upload_id}:finalize",
            json={"expected_size": expected_size, "pipelines": [{"name": "segment_nifti"}]},
        )
        response.raise_for_status()
        return response.json()["job_id"]


@dataclass(frozen=True)
class Frame:
    """One WebSocket progress frame, with the time it arrived."""

    t_s: float  # seconds since the finalize request was sent
    event: str
    step: str | None = None
    progress: float | None = None
    step_progress: float | None = None
    error: str | None = None

    @classmethod
    def from_message(cls, message: dict, t_s: float) -> Frame:
        return cls(
            t_s=t_s,
            event=message.get("event", ""),
            step=message.get("step"),
            progress=message.get("progress"),
            step_progress=message.get("step_progress"),
            error=message.get("error"),
        )

    @property
    def is_terminal(self) -> bool:
        return self.event in TERMINAL_EVENTS


async def watch_job(
    ws_base_url: str, job_id: str, started_at: float, timeout_s: float
) -> list[Frame]:
    """Collect every frame of the job until it completes, fails or is cancelled.

    ``started_at`` is the ``time.monotonic()`` value the frame times count from.
    """
    frames: list[Frame] = []
    url = f"{ws_base_url}/ws/pipeline/{job_id}"
    try:
        async with asyncio.timeout(timeout_s), websockets.connect(url, max_size=None) as ws:
            async for raw in ws:
                frame = Frame.from_message(json.loads(raw), time.monotonic() - started_at)
                frames.append(frame)
                if frame.is_terminal:
                    return frames
    except TimeoutError:
        raise TimeoutError(f"job did not finish within --timeout ({timeout_s:.0f} s)") from None
    raise ConnectionError("WebSocket closed before the job finished")
