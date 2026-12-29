"""Typed configuration for pipeline steps (validated, no silent ignores)."""

from .dicom_to_nifti import DicomToNiftiStepConfig
from .downscale_volume import DownscaleVolumeStepConfig

__all__ = ["DicomToNiftiStepConfig", "DownscaleVolumeStepConfig"]
