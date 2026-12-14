"""verify_geometry: GEO nadir vs SCPosition and M15 fill-leak checks (synthetic data)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import h5py
import numpy as np

_SRC = Path(__file__).resolve().parents[1] / "scripts" / "verify_geometry.py"
_spec = importlib.util.spec_from_file_location("verify_geometry_under_test", _SRC)
vg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vg)

N_SCANS, ROWS, COLS = 4, 16, 3200
SCALE, OFFSET = 0.00039009, -0.02
GOOD_RAW = 24000  # ~298 K


def _geodetic_to_ecef(lat_deg: float, lon_deg: float, h: float = 830e3) -> tuple[float, float, float]:
    lat, lon = np.radians(lat_deg), np.radians(lon_deg)
    n = vg._A / np.sqrt(1 - vg._E2 * np.sin(lat) ** 2)
    return (
        (n + h) * np.cos(lat) * np.cos(lon),
        (n + h) * np.cos(lat) * np.sin(lon),
        (n * (1 - vg._E2) + h) * np.sin(lat),
    )


def _geo(lon_shift_deg: float = 0.0):
    """Track at lon 10E, lat 60..61N; GEO grid centred on the track (+ optional shift)."""
    sc_lat = np.linspace(60.0, 61.0, N_SCANS)
    sc_lon = np.full(N_SCANS, 10.0)
    pos = np.array([_geodetic_to_ecef(a, o) for a, o in zip(sc_lat, sc_lon)])
    lat = np.repeat(np.interp(np.arange(N_SCANS * ROWS), np.arange(N_SCANS) * ROWS + ROWS // 2, sc_lat)[:, None], COLS, 1)
    cross = (np.arange(COLS) - (COLS - 1) / 2) * 0.01
    lon = 10.0 + lon_shift_deg + np.tile(cross, (N_SCANS * ROWS, 1))
    return pos, lat, lon


def test_nadir_aligned_passes_with_small_offset():
    pos, lat, lon = _geo()
    status, detail = vg.check_geo_nadir(pos, lat, lon)
    assert status == vg.PASS, detail
    assert vg.nadir_offsets_km(pos, lat, lon).max() < 2.0


def test_nadir_displaced_grid_warns():
    pos, lat, lon = _geo(lon_shift_deg=0.5)  # ~28 km at 60N
    d = vg.nadir_offsets_km(pos, lat, lon)
    assert 20 < d.min() and d.max() < 40
    status, _ = vg.check_geo_nadir(pos, lat, lon)
    assert status == vg.WARN


def test_nadir_skips_fill_geolocation_and_zero_position():
    pos, lat, lon = _geo()
    pos[0] = 0.0
    lat[ROWS * 1 + ROWS // 2, :] = -999.3
    d = vg.nadir_offsets_km(pos, lat, lon)
    assert d.size == N_SCANS - 2


def test_m15_bt_masks_all_fill_codes():
    raw = np.full((8, 8), GOOD_RAW, dtype=np.uint16)
    raw[0, 0], raw[1, 1], raw[2, 2] = 65533, 65534, 65535
    bt = vg.m15_brightness_temperature(raw, np.array([SCALE, OFFSET]))
    assert bt.mask.sum() == 3
    assert 280 < bt.compressed().min() and bt.compressed().max() < 305


def test_fill_leak_clean_passes():
    raw = np.full((64, 64), GOOD_RAW, dtype=np.uint16)
    raw[:4] = 65533
    status, _ = vg.check_fill_leak(vg.m15_brightness_temperature(raw, np.array([SCALE, OFFSET])))
    assert status == vg.PASS


def test_fill_leak_detected_when_fill_not_masked():
    raw = np.full((64, 64), GOOD_RAW, dtype=np.uint16)
    raw[:8] = 65533
    bt = vg.m15_brightness_temperature(raw, np.array([SCALE, OFFSET]))
    leaked = np.ma.masked_array(bt.data, mask=(raw == 65535))  # renderer bug: only 65535 masked
    assert leaked.compressed().max() > 305  # the fill calibrates hot
    status, detail = vg.check_fill_leak(leaked)
    assert status == vg.WARN, detail


def test_run_geometry_checks_on_files(tmp_path):
    pos, lat, lon = _geo(lon_shift_deg=0.5)
    with h5py.File(tmp_path / "GMTCO_j01_x.h5", "w") as f:
        g = f.create_group("All_Data/VIIRS-MOD-GEO-TC_All")
        g.create_dataset("SCPosition", data=pos)
        g.create_dataset("Latitude", data=lat.astype(np.float32))
        g.create_dataset("Longitude", data=lon.astype(np.float32))
    raw = np.full((64, 64), GOOD_RAW, dtype=np.uint16)
    raw[:4] = 65533
    with h5py.File(tmp_path / "SVM15_j01_x.h5", "w") as f:
        g = f.create_group("All_Data/VIIRS-M15-SDR_All")
        g.create_dataset("Radiance", data=raw)
        g.create_dataset("RadianceFactors", data=np.array([SCALE, OFFSET], dtype=np.float32))
    rows = vg.run_geometry_checks(str(tmp_path))
    by = {r[0].split()[0] + r[0].split()[1]: r[1] for r in rows}
    assert by["GEOnadir"] == vg.WARN
    assert by["M15fill"] == vg.PASS
