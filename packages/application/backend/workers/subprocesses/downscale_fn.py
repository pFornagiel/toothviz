"""Pure compute: shrink an oversized NIfTI scan by averaging neighbouring voxels.

Runs in a subprocess via WorkerPool. Receives and returns plain strings only.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

import nibabel as nib
import numpy as np
from scipy.sparse import csr_array

from backend.workers.subprocesses._progress import emit_progress

logger = logging.getLogger(__name__)

OUTPUT_FILENAME = "downscaled.nii.gz"

# Progress reached once the scan is loaded, and once it is averaged; the rest is saving.
_LOADED = 0.3
_AVERAGED = 0.8

Shape = tuple[int, ...]


def downscale_volume(
    input_path: str,
    out_dir: str,
    max_voxels: int,
    coarsest_voxel_mm: float,
    progress_queue=None,
) -> str:
    """Write a smaller copy of the scan and return its path.

    Returns ``input_path`` itself when the scan does not need to be smaller.
    """
    img = nib.squeeze_image(nib.load(input_path))
    voxel_mm = img.header.get_zooms()[:3]
    new_shape = choose_shape(img.shape, voxel_mm, max_voxels, coarsest_voxel_mm)
    if new_shape == img.shape:
        logger.info("Scan kept as it is: shape=%s voxel=%s mm", img.shape, voxel_mm)
        return input_path

    volume = np.asanyarray(img.dataobj)
    emit_progress(progress_queue, _LOADED)
    smaller = average_to_shape(
        volume,
        new_shape,
        progress=lambda done: emit_progress(
            progress_queue, _LOADED + (_AVERAGED - _LOADED) * done
        ),
    )
    del volume

    affine = downscaled_affine(img.affine, img.shape, new_shape)
    result = nib.Nifti1Image(smaller, affine, img.header)
    result.set_data_dtype(smaller.dtype)
    output_path = Path(out_dir) / OUTPUT_FILENAME
    output_path.parent.mkdir(parents=True, exist_ok=True)
    nib.save(result, str(output_path))
    emit_progress(progress_queue, 1.0)

    logger.info(
        "Scan downscaled: shape %s -> %s, voxel %s -> %s mm",
        img.shape, new_shape, voxel_mm, result.header.get_zooms(),
    )
    return str(output_path)


def choose_shape(
    shape: Shape,
    voxel_mm: tuple[float, ...],
    max_voxels: int,
    coarsest_voxel_mm: float,
) -> Shape:
    """Shape that fits ``max_voxels``, or gets as close as ``coarsest_voxel_mm`` allows.

    Axes that already have larger voxels than needed keep their size, so a scan is
    never upsampled.
    """
    if len(shape) != 3 or np.prod(shape, dtype=np.int64) <= max_voxels:
        return shape
    extent_mm = np.multiply(shape, voxel_mm)
    fitting_voxel_mm = np.cbrt(np.prod(extent_mm) / max_voxels)
    new_voxel_mm = np.maximum(voxel_mm, min(fitting_voxel_mm, coarsest_voxel_mm))
    return tuple(int(n) for n in np.rint(extent_mm / new_voxel_mm))


def average_to_shape(
    volume: np.ndarray,
    new_shape: Shape,
    progress: Callable[[float], None] = lambda done: None,
) -> np.ndarray:
    """Shrink ``volume``: every new voxel is the mean of the old voxels it covers.

    Averaging uses all the measured data, so it lowers noise, and it cannot create
    values outside the original range. Interpolating at the new voxel centres would
    skip data and alias fine structures.

    Works slice by slice, so the only large arrays are the input and the output.
    """
    to_x, to_y, to_z = (_averaging_weights(n, new_n) for n, new_n in zip(volume.shape, new_shape))
    to_x, to_y = csr_array(to_x), csr_array(to_y)  # almost all weights are 0
    result = np.zeros(new_shape, dtype=np.float32, order="F")
    depth = volume.shape[2]
    for z in range(depth):
        small_slice = to_x @ volume[:, :, z].astype(np.float32) @ to_y.T
        for new_z in np.flatnonzero(to_z[:, z]):
            result[:, :, new_z] += to_z[new_z, z] * small_slice
        progress((z + 1) / depth)

    if np.issubdtype(volume.dtype, np.integer):
        return np.rint(result, out=result).astype(volume.dtype.newbyteorder("="))
    return result


def _averaging_weights(size: int, new_size: int) -> np.ndarray:
    """(new_size, size) matrix: the share of each old voxel in each new voxel, along one axis."""
    factor = size / new_size
    old = np.arange(size)
    new_start = np.arange(new_size)[:, np.newaxis] * factor
    overlap = np.minimum(new_start + factor, old + 1) - np.maximum(new_start, old)
    return (overlap.clip(min=0) / factor).astype(np.float32)


def downscaled_affine(affine: np.ndarray, shape: Shape, new_shape: Shape) -> np.ndarray:
    """Affine that keeps the smaller volume at exactly the same place in the patient."""
    factors = np.divide(shape, new_shape)
    # The first new voxel covers old voxels 0..factor, so its centre is not at old voxel 0.
    first_centre = (factors - 1) / 2
    return affine @ nib.affines.from_matvec(np.diag(factors), first_centre)
