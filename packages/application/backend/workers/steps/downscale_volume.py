from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from backend.workers.steps.base import (
    OutputArtifact,
    StepContext,
    StepResult,
    WORKER_POOL_DICOM,
)
from backend.workers.steps.configs import DownscaleVolumeStepConfig
from backend.workers.steps.progress_queue import parse_float_progress, run_with_progress_pump
from backend.workers.subprocesses.downscale_fn import downscale_volume


@dataclass
class DownscaleVolumeStep:
    """Bring oversized scans down to a size the viewer and the models handle well.

    Runs first (right after DICOM conversion, if there is one), so every later step and
    the viewer work on the same, smaller volume. The original upload stays stored.
    """

    name: str = "downscale_volume"
    config: DownscaleVolumeStepConfig = field(default_factory=DownscaleVolumeStepConfig)

    async def run(self, ctx: StepContext) -> StepResult:
        async def _downscale(progress_queue) -> str:
            return await ctx.run_in_worker_pool(
                WORKER_POOL_DICOM,  # the pool that prepares scans; never busy with segmentation
                downscale_volume,
                str(ctx.current_input_path),
                str(ctx.work_dir / "downscale_output"),
                self.config.max_voxels,
                self.config.coarsest_voxel_mm,
                progress_queue,
            )

        volume_path = Path(
            await run_with_progress_pump(
                ctx,
                self.name,
                _downscale,
                parse_item=parse_float_progress,
            )
        )

        # A NIfTI upload that was small enough is already stored and shown by the viewer.
        # Anything else is a temporary file of this job and has to be published.
        already_stored = not volume_path.is_relative_to(ctx.work_dir)
        artifacts = [] if already_stored else [
            OutputArtifact(path=volume_path, kind="nifti_derived", purpose="viewer_volume"),
        ]
        return StepResult(next_input_path=volume_path, artifacts=artifacts)
