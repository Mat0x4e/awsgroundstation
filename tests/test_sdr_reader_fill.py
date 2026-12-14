"""SDRReader must mask every VIIRS uint16 fill code (>= 65528), not only 65535.

Synthetic granule, M15-like geometry: 16-row scans, bow-tie deletion (65533)
on detector rows 0, 1, 14, 15 of each scan, and whole missing scans (65534).
Regression for contact #10: 65533/65534 were calibrated as ~381 K radiances.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import h5py
import numpy as np
import pytest

_SRC = Path(__file__).resolve().parents[1] / "scripts" / "viirs" / "sdr_reader.py"
_spec = importlib.util.spec_from_file_location("sdr_reader_under_test", _SRC)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
SDRReader = _mod.SDRReader

SCALE, OFFSET = 0.00039009, -0.02
N_SCANS, ROWS, COLS = 4, 16, 32
VALID = 40000


def _write(path: Path, group: str, ds: str, fac: str, raw: np.ndarray) -> Path:
    with h5py.File(path, "w") as f:
        g = f.create_group(f"All_Data/{group}")
        g.create_dataset(ds, data=raw)
        g.create_dataset(fac, data=np.array([SCALE, OFFSET], dtype=np.float32))
    return path


def _granule() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    raw = np.full((N_SCANS * ROWS, COLS), VALID, dtype=np.uint16)
    bowtie = np.zeros(raw.shape, dtype=bool)
    for s in range(N_SCANS):
        for r in (0, 1, 14, 15):
            bowtie[s * ROWS + r, :] = True
    raw[bowtie] = 65533
    missing_scan = np.zeros(raw.shape, dtype=bool)
    missing_scan[3 * ROWS:4 * ROWS, :] = True  # last scan lost
    raw[missing_scan] = 65534
    return raw, bowtie & ~missing_scan, missing_scan


@pytest.mark.parametrize(
    "group,ds,fac,method",
    [
        ("VIIRS-M15-SDR_All", "Radiance", "RadianceFactors", "read_radiance"),
        ("VIIRS-I1-SDR_All", "Reflectance", "ReflectanceFactors", "read_reflectance"),
    ],
)
def test_all_fill_codes_masked(tmp_path, group, ds, fac, method):
    raw, bowtie, missing = _granule()
    h5 = _write(tmp_path / "g.h5", group, ds, fac, raw)
    out = getattr(SDRReader(), method)(h5)

    assert out.shape == raw.shape
    assert np.ma.getmaskarray(out)[bowtie].all(), "65533 bow-tie pixels not masked"
    assert np.ma.getmaskarray(out)[missing].all(), "65534 missing-scan pixels not masked"
    valid = ~(bowtie | missing)
    assert not np.ma.getmaskarray(out)[valid].any()
    np.testing.assert_allclose(
        out.data[valid], VALID * SCALE + OFFSET, rtol=1e-5
    )
    # No fill code may leak into the value range (would be ~25 K above valid).
    assert out.compressed().max() == pytest.approx(VALID * SCALE + OFFSET, rel=1e-5)


@pytest.mark.parametrize("code", [65528, 65529, 65530, 65531, 65532, 65535])
def test_every_code_in_fill_range_masked(tmp_path, code):
    raw = np.full((ROWS, COLS), VALID, dtype=np.uint16)
    raw[0, 0] = code
    h5 = _write(tmp_path / "g.h5", "VIIRS-M15-SDR_All", "Radiance", "RadianceFactors", raw)
    out = SDRReader().read_radiance(h5)
    assert out.mask[0, 0]
    assert out.mask.sum() == 1


def test_largest_valid_code_not_masked(tmp_path):
    raw = np.full((ROWS, COLS), VALID, dtype=np.uint16)
    raw[0, 0] = 65527
    h5 = _write(tmp_path / "g.h5", "VIIRS-M15-SDR_All", "Radiance", "RadianceFactors", raw)
    out = SDRReader().read_radiance(h5)
    assert not np.ma.getmaskarray(out).any()
