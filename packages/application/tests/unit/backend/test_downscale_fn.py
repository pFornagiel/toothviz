"""downscale_volume: when a scan is shrunk, to what size, and that nothing moves or shifts."""

import queue

import nibabel as nib
import numpy as np
import pytest

from backend.workers.steps.configs import DownscaleVolumeStepConfig
from backend.workers.subprocesses.downscale_fn import (
    average_to_shape,
    choose_shape,
    downscale_volume,
)

DEFAULTS = DownscaleVolumeStepConfig()


def _shape(shape, voxel_mm):
    return choose_shape(shape, voxel_mm, DEFAULTS.max_voxels, DEFAULTS.coarsest_voxel_mm)


def _save(path, data, affine):
    nib.save(nib.Nifti1Image(data, affine), str(path))
    return str(path)


# --- which size ---------------------------------------------------------------------

@pytest.mark.parametrize("shape, voxel_mm", [
    ((370, 349, 169), (0.3, 0.3, 0.3)),    # typical ToothFairy3 scan
    ((512, 512, 298), (0.3, 0.3, 0.3)),    # largest ToothFairy3 scan
    ((400, 400, 400), (0.125,) * 3),       # fine voxels, but a small field of view
    ((700, 700, 700), (0.3, 0.3, 0.3)),    # large, but already as coarse as allowed
    ((700, 700, 700), (0.4, 0.4, 0.4)),    # coarser than that: must not be upsampled
])
def test_scan_keeps_its_shape(shape, voxel_mm):
    assert _shape(shape, voxel_mm) == shape


def test_large_field_of_view_stops_at_the_coarsest_voxel():
    # The reference large CBCT: 172 x 172 x 152 mm at 0.2 mm, 562 million voxels.
    assert _shape((860, 860, 760), (0.2, 0.2, 0.2)) == (573, 573, 507)


def test_small_field_of_view_keeps_as_much_detail_as_fits():
    # 50 mm endodontic scan at 0.08 mm: fits the budget well before 0.3 mm.
    shape = _shape((625, 625, 625), (0.08, 0.08, 0.08))
    assert shape == (431, 431, 431)
    assert np.prod(shape) == pytest.approx(DEFAULTS.max_voxels, rel=0.01)


def test_only_axes_with_fine_voxels_shrink():
    # Thick-slice scan: the 1 mm slices are kept.
    assert _shape((1000, 1000, 200), (0.2, 0.2, 1.0)) == (667, 667, 200)


# --- averaging ----------------------------------------------------------------------

def test_whole_factor_is_the_plain_block_mean():
    volume = np.random.default_rng(0).normal(size=(6, 4, 8)).astype(np.float32)
    blocks = volume.reshape(3, 2, 2, 2, 4, 2).mean(axis=(1, 3, 5))
    np.testing.assert_allclose(average_to_shape(volume, (3, 2, 4)), blocks, atol=1e-6)


def test_fractional_factor_shares_a_voxel_between_its_neighbours():
    # Factor 1.5: the middle voxel counts half for each output voxel.
    volume = np.array([0.0, 30.0, 90.0], dtype=np.float32).reshape(3, 1, 1)
    np.testing.assert_allclose(average_to_shape(volume, (2, 1, 1)).ravel(), [10.0, 70.0])


def test_intensities_keep_their_mean_and_range():
    volume = np.random.default_rng(1).integers(-1000, 3000, size=(30, 27, 24)).astype(np.int16)
    result = average_to_shape(volume, (20, 18, 16))
    assert result.dtype == np.int16
    assert result.mean() == pytest.approx(volume.mean(), abs=0.5)
    assert volume.min() <= result.min() and result.max() <= volume.max()


# --- the file -----------------------------------------------------------------------

def test_small_scan_is_returned_untouched(tmp_path):
    path = _save(tmp_path / "scan.nii.gz", np.zeros((8, 8, 8), np.int16), np.eye(4))
    out_dir = tmp_path / "out"
    assert downscale_volume(path, str(out_dir), max_voxels=512, coarsest_voxel_mm=2.0) == path
    assert not out_dir.exists()


@pytest.mark.parametrize("axcodes", ["LAS", "RAS", "PIR"])
def test_anatomy_stays_in_place(tmp_path, axcodes):
    """A bright ball has the same centre, in patient millimetres, before and after."""
    ras_to_axes = nib.orientations.inv_ornt_aff(
        nib.orientations.axcodes2ornt(axcodes), (60, 54, 48)
    )
    affine = nib.affines.from_matvec(np.diag([0.2, 0.2, 0.2]), [-31.0, 12.0, 5.0]) @ ras_to_axes
    ijk = np.indices((60, 54, 48))
    ball = np.linalg.norm(ijk - np.array([22, 30, 17])[:, None, None, None], axis=0) < 8
    path = _save(tmp_path / "scan.nii.gz", (ball * 2000).astype(np.int16), affine)

    result = nib.load(downscale_volume(path, str(tmp_path), max_voxels=1, coarsest_voxel_mm=0.3))

    def centre_mm(data, aff):
        weights = data.astype(float)
        centre = [(axis * weights).sum() / weights.sum() for axis in np.indices(data.shape)]
        return nib.affines.apply_affine(aff, centre)

    assert result.shape == (40, 36, 32)
    np.testing.assert_allclose(result.header.get_zooms(), 0.3, atol=1e-5)
    assert nib.aff2axcodes(result.affine) == nib.aff2axcodes(affine)
    np.testing.assert_allclose(
        centre_mm(np.asarray(result.dataobj), result.affine),
        centre_mm(ball, affine),
        atol=0.01,
    )


def test_stored_scaling_is_applied_once(tmp_path):
    """Files that store value = slope * raw + inter come out with the real values."""
    img = nib.Nifti1Image(np.full((9, 9, 9), 100, np.int16), np.eye(4))
    img.header.set_slope_inter(2.0, -50.0)
    path = str(tmp_path / "scan.nii.gz")
    nib.save(img, path)
    assert nib.load(path).dataobj.slope == 2.0  # so the real value is 2 * 100 - 50

    result = nib.load(downscale_volume(path, str(tmp_path), 1, 1.5))
    assert result.shape == (6, 6, 6)
    np.testing.assert_allclose(result.get_fdata(), 150.0)


def test_progress_rises_to_one(tmp_path):
    path = _save(tmp_path / "scan.nii.gz", np.zeros((9, 9, 9), np.int16), np.eye(4))
    progress = queue.Queue()
    downscale_volume(path, str(tmp_path), 1, 1.5, progress)
    values = list(progress.queue)
    assert values == sorted(values)
    assert values[-1] == 1.0
