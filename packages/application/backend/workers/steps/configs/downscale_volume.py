"""Configuration for the downscale_volume pipeline step."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DownscaleVolumeStepConfig:
    """Both defaults come from ToothFairy3, the dataset the models are trained on."""

    # Scans up to this size are left alone. The largest of the 532 ToothFairy3 scans
    # has 512 x 512 x 298 = 78 million voxels (median: 23 million).
    max_voxels: int = 80_000_000

    # Voxels are never made larger than this, even if the scan then stays above
    # ``max_voxels``. Every ToothFairy3 scan has 0.3 mm voxels and the models resample
    # their input to 0.3 mm, so going coarser would cost segmentation quality.
    coarsest_voxel_mm: float = 0.3
