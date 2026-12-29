from __future__ import annotations

import asyncio
import concurrent.futures
import logging
from typing import Callable

from sqlalchemy.orm import Session

from backend.db.models import FileRecord, PipelineJob
from backend.db.repos.file_repo import FileRepo
from backend.db.repos.pipeline_job_repo import PipelineJobRepo
from backend.exceptions import ConflictError, ValidationError
from backend.schemas import PipelineWsCancelledMessage
from backend.services.storage_service import StorageService
from backend.utils.status import (
    PIPELINE_CANCEL_ACTIVE_STATUSES,
    PIPELINE_CANCEL_NOOP_STATUSES,
)
from backend.workers.pipeline_runner import run_pipeline
from backend.workers.steps.base import PipelineStep, StepContext, StepFactory
from backend.workers.steps.dicom_to_nifti import DicomToNiftiStep
from backend.workers.steps.downscale_volume import DownscaleVolumeStep
from backend.workers.worker_pool import WorkerPool
from backend.workers.ws_broadcaster import WSBroadcaster

logger = logging.getLogger(__name__)

# Steps the service adds itself (see ``_with_preparation_steps``).
_PREPARATION_STEP_NAMES = (DicomToNiftiStep.name, DownscaleVolumeStep.name)


def _with_preparation_steps(
    file_record: FileRecord,
    requested_steps: list[PipelineStep],
) -> list[PipelineStep]:
    """Put the steps that every scan needs in front of the requested ones.

    A mask gets none: it is stored exactly as the user made it.
    """
    preparation: list[PipelineStep] = []
    if file_record.kind == "dicom_zip":
        preparation.append(DicomToNiftiStep())
    if file_record.kind in ("dicom_zip", "nifti_raw"):
        preparation.append(DownscaleVolumeStep())
    return preparation + requested_steps


class JobPipelineService:
    """Synchronous facade that dispatches async pipeline work onto the FastAPI event loop.

    Threading model
    ---------------
    FastAPI/uvicorn runs a single asyncio event loop on the main thread.  Sync
    route handlers (and services they call) are offloaded to a thread-pool
    executor - meaning ``dispatch`` and ``cancel`` execute on *worker threads*,
    not on the event loop thread.

    ``run_pipeline`` is an async coroutine that must execute on the event loop
    (it awaits I/O, broadcasts over WebSockets, etc.).  We therefore need a
    thread-safe mechanism to schedule it from a non-async context.

    ``asyncio.run_coroutine_threadsafe`` is the standard library's answer: it
    submits a coroutine to a *foreign* event loop from any thread and returns a
    ``concurrent.futures.Future`` - a thread-safe handle that supports
    ``.cancel()``, ``.result()``, and ``.add_done_callback``.  This is
    distinct from ``asyncio.ensure_future`` / ``asyncio.create_task``, which
    are *not* thread-safe and must only be called from the loop thread.

    The captured ``self._loop`` reference is safe to hold because uvicorn keeps
    the same loop alive for the entire application lifespan.

    Cancellation marks the job cancelled in the DB first, cancels the asyncio
    pipeline future, then terminates worker-pool child processes via
    ``WorkerPool.force_stop`` when no other pipeline is still running (shared
    pools must not kill a sibling study). Kill-induced executor errors are
    mapped to ``CancelledError`` (and status transitions refuse to overwrite
    ``cancelled``). The next pipeline run recreates workers and may re-load
    the segmentation model.
    """

    def __init__(
        self,
        worker_pools: dict[str, WorkerPool],
        session_factory: Callable[[], Session],
        storage_service: StorageService,
        broadcaster: WSBroadcaster,
        step_registry: dict[str, StepFactory],
    ) -> None:
        self._worker_pools = worker_pools
        self._session_factory = session_factory
        self._storage_service = storage_service
        self._broadcaster = broadcaster
        self._step_registry = step_registry

        # Captured here so that dispatch(), which runs on a worker thread, can
        # hand coroutines back to this loop (see class docstring).
        self._loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()

        # Maps job_id -> concurrent.futures.Future wrapping the pipeline task.
        # concurrent.futures.Future is used (rather than asyncio.Task) because
        # it is thread-safe: cancel() and add_done_callback() can be called
        # from any thread.
        self._running: dict[str, concurrent.futures.Future[None]] = {}

    def dispatch(
        self,
        file_record: FileRecord,
        pipelines: list[dict],
        db: Session,
    ) -> str | None:
        """Build step chain, update the study's singleton PipelineJob, and schedule execution.

        This method is synchronous because it is called from UploadService,
        which is itself invoked via FastAPI's sync-route thread-pool. Async
        work is handed off via ``run_coroutine_threadsafe`` (see class docstring).
        """
        requested_steps: list[PipelineStep] = []
        for item in pipelines:
            factory = self._step_registry[item["name"]]
            requested_steps.append(factory(item.get("config", {})))

        steps = _with_preparation_steps(file_record, requested_steps)
        if not steps:
            return None

        active = PipelineJobRepo(db).get_active_for_study(file_record.study_id)
        if active is not None:
            raise ConflictError(
                f"pipeline already {active.status} for this study "
                f"(job_id={active.id})"
            )

        job = PipelineJobRepo(db).prepare_dispatch(
            file_record.study_id,
            [s.name for s in steps],
        )
        return self._schedule(job.id, steps, file_record)

    def retry(self, study_id: str, db: Session) -> str:
        """Re-run the pipeline for a failed/cancelled study that still has a source upload."""
        job = PipelineJobRepo(db).get_by_study_id(study_id)
        if job.status in ("queued", "running"):
            raise ConflictError(
                f"pipeline already {job.status} for this study (job_id={job.id})"
            )
        if job.status not in ("failed", "cancelled"):
            raise ValidationError(
                f"pipeline can only be retried when failed or cancelled "
                f"(current status={job.status})"
            )
        if not job.source_file_id:
            raise ValidationError("study has no uploaded source file to retry")

        file_record = FileRepo(db).get(job.source_file_id)
        # Clear prior *derived* viewer bindings so a fresh run can replace them.
        # Never clear the source upload itself — nifti_raw studies use that
        # file as viewer_volume, unless it had to be downscaled.
        file_repo = FileRepo(db)
        file_repo.clear_viewer_purpose(
            study_id, "viewer_volume", exclude_file_id=job.source_file_id
        )
        file_repo.clear_viewer_purpose(
            study_id, "viewer_overlay", exclude_file_id=job.source_file_id
        )
        if file_record.kind == "nifti_raw":
            # A downscaled copy may have replaced the upload in the viewer.
            file_record.viewer_purpose = "viewer_volume"
        db.commit()

        steps = self._steps_from_names(list(job.steps or []), file_record)
        if not steps:
            raise ValidationError("no pipeline steps available to retry")

        prepared = PipelineJobRepo(db).prepare_dispatch(
            study_id,
            [s.name for s in steps],
        )
        return self._schedule(prepared.id, steps, file_record)

    def _schedule(
        self,
        job_id: str,
        steps: list[PipelineStep],
        file_record: FileRecord,
    ) -> str:
        """Build StepContext and hand ``run_pipeline`` to the event loop."""
        display = file_record.display_name or "file"
        current_path = self._storage_service.engine.get_study_file_path(
            file_record.study_id,
            file_record.id,
            display,
        )

        ctx = StepContext(
            job_id=job_id,
            study_id=file_record.study_id,
            current_input_path=current_path,
            work_dir=self._storage_service.engine.get_job_workspace_dir(job_id),
            broadcaster=self._broadcaster,
            worker_pools=self._worker_pools,
        )

        future: concurrent.futures.Future[None] = asyncio.run_coroutine_threadsafe(
            run_pipeline(
                job_id,
                steps,
                ctx,
                self._storage_service,
                self._session_factory,
            ),
            self._loop,
        )

        self._running[job_id] = future
        future.add_done_callback(lambda _f: self._running.pop(job_id, None))

        logger.debug("Scheduled pipeline job %s with %d step(s)", job_id, len(steps))
        return job_id

    def _steps_from_names(
        self,
        step_names: list[str],
        file_record: FileRecord,
    ) -> list[PipelineStep]:
        """Rebuild a step chain from stored names.

        Preparation steps are added from the file kind rather than the names, so
        studies stored before a preparation step existed get it too.
        """
        requested_steps: list[PipelineStep] = []
        for name in dict.fromkeys(step_names):  # unique, in order
            if name in _PREPARATION_STEP_NAMES:
                continue
            if name not in self._step_registry:
                raise ValidationError(f"unknown pipeline step: {name}")
            requested_steps.append(self._step_registry[name]({}))
        return _with_preparation_steps(file_record, requested_steps)

    def cancel(self, job_id: str) -> bool:
        """Cancel a running pipeline job; kill worker processes when safe.

        Cancels the asyncio pipeline future. Shared worker pools are only
        ``force_stop``'d when no *other* pipeline is in ``_running`` — otherwise
        a sibling study would lose its in-flight DICOM/segmentation work.
        When siblings remain, cancel is soft for the pool (orchestrator
        ``CancelledError``); orphaned CPU work may finish but cannot overwrite
        a persisted ``cancelled`` status.

        If ``job_id`` is not in ``_running``, this is a no-op (no pool recreate)
        so stale DB rows do not reload the segmentation model.
        """
        future = self._running.get(job_id)
        if future is None:
            return False
        future.cancel()
        # Pools are process-wide singletons; only hard-kill when this job is alone.
        if not any(jid != job_id for jid in self._running):
            self._force_stop_worker_pools()
        return True

    def _force_stop_worker_pools(self) -> None:
        for name, pool in self._worker_pools.items():
            try:
                pool.force_stop()
            except Exception:
                logger.exception("Failed to force-stop worker pool %s", name)

    def cancel_for_study(self, study_id: str, db: Session) -> PipelineJob:
        """Cancel the study's pipeline job and return the updated job row.

        Accepts ``queued`` / ``running`` (mark cancelled, then kill workers) and
        ``created`` (pre-dispatch: mark cancelled in DB only). Already finished
        (``cancelled`` / ``completed`` / ``failed`` / ``ready``) is a no-op
        success. Other statuses raise ``ConflictError``.
        """
        repo = PipelineJobRepo(db)
        job = repo.get_by_study_id(study_id)

        # Finished / never-pipelined: late clicks must not 409.
        if job.status in PIPELINE_CANCEL_NOOP_STATUSES:
            return job

        # Pre-dispatch: DB only — no worker kill and no WS broadcast.
        if job.status == "created":
            return repo.set_status(job.id, "cancelled")

        if job.status not in PIPELINE_CANCEL_ACTIVE_STATUSES:
            raise ConflictError(
                f"pipeline can only be cancelled when created, queued, or running "
                f"(status={job.status}, job_id={job.id})"
            )

        # Atomic so a concurrent completed/failed commit is not overwritten.
        # Also persists cancelled before killing workers so a BrokenProcessPool
        # race cannot mark failed, and blocks begin-run (queued/running → running).
        status = repo.update_status_if(
            job.id,
            "cancelled",
            from_statuses=PIPELINE_CANCEL_ACTIVE_STATUSES,
        )
        job = repo.get(job.id)
        if status != "cancelled":
            return job

        found = self.cancel(job.id)
        if not found:
            asyncio.run_coroutine_threadsafe(
                self._broadcaster.broadcast(
                    job.id,
                    PipelineWsCancelledMessage(job_id=job.id).model_dump(mode="json"),
                ),
                self._loop,
            )
        return job

    def get_status(self, job_id: str, db: Session):
        return PipelineJobRepo(db).get(job_id)

    async def shutdown(self) -> None:
        """Cancel in-flight jobs, kill worker processes, and tear down pools."""
        for future in list(self._running.values()):
            future.cancel()
        self._force_stop_worker_pools()
        for pool in self._worker_pools.values():
            pool.shutdown(wait=False)
