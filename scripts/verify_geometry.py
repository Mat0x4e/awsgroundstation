"""Optional product-geometry checks for a VIIRS SDR pass (local HDF5 files).

Two independent checks, both pure numpy/h5py (no AWS, no TLE):

(a) GEO nadir vs onboard SCPosition
    The GMTCO (VIIRS-MOD-GEO-TC) file stores the onboard spacecraft ECEF position
    (``SCPosition``, metres, one per scan).  Its sub-satellite point must sit on the
    centre column of the granule's Latitude/Longitude grid.  A large offset means the
    geolocation grid is displaced (contact #10 investigation).  WARN above 10 km.

(b) Fill-leak detector (M15)
    After masking uint16 fill codes (>= 65528) the 10.7 um brightness temperature must
    not contain pixels above ~305 K on a normal scene.  Unmasked fill codes calibrate
    to ~381 K, so a non-zero fraction means fill leaked into the image.  FAIL/WARN
    above ``LEAK_FRACTION_MAX``.

Usage:
    python scripts/verify_geometry.py <dir-with-GMTCO_*.h5-and-SVM15_*.h5>
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
from typing import Iterable

import numpy as np

PASS, WARN, FAIL, SKIP = "PASS", "WARN", "FAIL", "SKIP"

NADIR_WARN_KM = 10.0
LEAK_BT_K = 305.0
LEAK_FRACTION_MAX = 1e-4
FILL_MIN = 65528  # VIIRS uint16 fill / special codes are >= 65528

# WGS84
_A = 6378137.0
_F = 1.0 / 298.257223563
_E2 = _F * (2.0 - _F)

# M15 central wavelength (um) and Planck constants as used in analysis a3_m15.py
_M15_WL_UM = 10.763
_C1 = 1.191042e8
_C2 = 1.4387752e4


def ecef_to_geodetic(x: float, y: float, z: float) -> tuple[float, float]:
    """ECEF metres -> (lat_deg, lon_deg) on WGS84 (fixed-point iteration)."""
    lon = np.arctan2(y, x)
    p = np.hypot(x, y)
    lat = np.arctan2(z, p * (1.0 - _E2))
    for _ in range(8):
        n = _A / np.sqrt(1.0 - _E2 * np.sin(lat) ** 2)
        lat = np.arctan2(z + _E2 * n * np.sin(lat), p)
    return float(np.degrees(lat)), float(np.degrees(lon))


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance in km (vectorised)."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = (
        np.sin((p2 - p1) / 2) ** 2
        + np.cos(p1) * np.cos(p2) * np.sin(np.radians(np.asarray(lon2) - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * np.arcsin(np.sqrt(a))


def nadir_offsets_km(
    sc_position: np.ndarray, lat: np.ndarray, lon: np.ndarray, rows_per_scan: int = 16
) -> np.ndarray:
    """Distance (km) between SCPosition sub-satellite point and the GEO nadir column.

    sc_position: (n_scans, 3) ECEF metres.  lat/lon: (n_scans*rows_per_scan, n_cols).
    The GEO nadir is the mean of the two centre columns at the middle row of each scan.
    """
    n_cols = lat.shape[1]
    c0, c1 = n_cols // 2 - 1, n_cols // 2
    out = []
    for s in range(sc_position.shape[0]):
        r = s * rows_per_scan + rows_per_scan // 2
        if r >= lat.shape[0]:
            break
        x, y, z = (float(v) for v in sc_position[s])
        if not np.isfinite([x, y, z]).all() or (x == 0 and y == 0 and z == 0):
            continue  # missing scan
        if lat[r, c0] < -900 or lat[r, c1] < -900:
            continue  # fill geolocation
        glat = (lat[r, c0] + lat[r, c1]) / 2.0
        glon = (lon[r, c0] + lon[r, c1]) / 2.0
        slat, slon = ecef_to_geodetic(x, y, z)
        out.append(float(haversine_km(slat, slon, glat, glon)))
    return np.asarray(out)


def check_geo_nadir(
    sc_position: np.ndarray, lat: np.ndarray, lon: np.ndarray, warn_km: float = NADIR_WARN_KM
) -> tuple[str, str]:
    d = nadir_offsets_km(sc_position, lat, lon)
    if d.size == 0:
        return SKIP, "no usable scans"
    detail = f"GEO nadir vs SCPosition: mean {d.mean():.2f} km, max {d.max():.2f} km ({d.size} scans)"
    return (WARN if d.max() > warn_km else PASS), detail + f" (threshold {warn_km:g} km)"


def m15_brightness_temperature(raw: np.ndarray, factors: np.ndarray) -> np.ma.MaskedArray:
    """BT (K) from raw uint16 M15 counts, masking every fill code >= 65528."""
    scale, offset = float(np.ravel(factors)[0]), float(np.ravel(factors)[1])
    mask = raw >= FILL_MIN
    rad = raw.astype(np.float64) * scale + offset
    with np.errstate(all="ignore"):
        bt = _C2 / (_M15_WL_UM * np.log(_C1 / (_M15_WL_UM**5 * rad) + 1.0))
    mask |= ~np.isfinite(bt)
    return np.ma.masked_array(bt, mask=mask)


def check_fill_leak(
    bt: np.ma.MaskedArray, bt_max_k: float = LEAK_BT_K, max_fraction: float = LEAK_FRACTION_MAX
) -> tuple[str, str]:
    valid = bt.compressed()
    if valid.size == 0:
        return SKIP, "no valid M15 pixels"
    frac = float((valid > bt_max_k).mean())
    detail = f"M15 BT > {bt_max_k:g} K after masking: {frac:.4%} of {valid.size} pixels"
    return (WARN if frac > max_fraction else PASS), detail


def _first_dataset(f, name: str):
    found = []
    f.visititems(lambda n, o: found.append(o) if n.split("/")[-1] == name and hasattr(o, "shape") else None)
    return found[0] if found else None


def run_geometry_checks(sdr_dir: str) -> list[tuple[str, str, str]]:
    """Run both checks over every GMTCO_*/SVM15_* file in *sdr_dir*; return table rows."""
    import h5py

    rows: list[tuple[str, str, str]] = []
    gmtco = sorted(glob.glob(os.path.join(sdr_dir, "GMTCO_*.h5")))
    svm15 = sorted(glob.glob(os.path.join(sdr_dir, "SVM15_*.h5")))
    if not gmtco:
        rows.append(("GEO nadir vs SCPosition", SKIP, f"no GMTCO_*.h5 in {sdr_dir}"))
    for p in gmtco:
        with h5py.File(p, "r") as f:
            pos, la, lo = (_first_dataset(f, n) for n in ("SCPosition", "Latitude", "Longitude"))
            if pos is None or la is None or lo is None:
                rows.append((f"GEO nadir {os.path.basename(p)[:30]}", SKIP, "datasets missing"))
                continue
            st, dt = check_geo_nadir(pos[()], la[()], lo[()])
        rows.append((f"GEO nadir {os.path.basename(p)[:30]}", st, dt))
    if not svm15:
        rows.append(("M15 fill leak", SKIP, f"no SVM15_*.h5 in {sdr_dir}"))
    for p in svm15:
        with h5py.File(p, "r") as f:
            raw, fac = _first_dataset(f, "Radiance"), _first_dataset(f, "RadianceFactors")
            if raw is None or fac is None:
                rows.append((f"M15 fill leak {os.path.basename(p)[:28]}", SKIP, "datasets missing"))
                continue
            st, dt = check_fill_leak(m15_brightness_temperature(raw[()], fac[()]))
        rows.append((f"M15 fill leak {os.path.basename(p)[:28]}", st, dt))
    return rows


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sdr_dir")
    args = ap.parse_args(list(argv) if argv is not None else None)
    rows = run_geometry_checks(args.sdr_dir)
    for n, s, d in rows:
        print(f"{n:<48} {s:<5} {d}")
    return 1 if any(s == FAIL for _, s, _ in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
