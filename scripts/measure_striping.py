#!/usr/bin/env python3
"""Measure detector striping amplitude of a VIIRS reflective band on dark pixels.

Usage::

    python scripts/measure_striping.py --band M3 --sdr-dir <dir with SVM03_*.h5>
    python scripts/measure_striping.py --band I1 --sdr-dir <dir> --dark-max 0.10

For each band the granules are concatenated (as in production), the pixels
below ``--dark-max`` reflectance (dark sea) are kept, and the mean of each row
over those pixels is computed. The slow along-track trend is removed with a
running mean over 4 detector periods (it contains the periodic stripe pattern
an integer number of times, so the stripe survives). The residual is then
averaged per detector index (row mod n_detectors).

Reported, for the raw data, the OLD method (``destripe_additive``) and the NEW
method (``destripe``, per-detector histogram matching):

* ``p2p``  : max - min of the per-detector mean residual (reflectance units)
* ``rms``  : rms of the per-detector mean residual
* ``p2p_pct``: ``p2p`` relative to the mean dark level

``measure()`` is importable for tests (works on any masked 2-D array).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

N_DETECTORS = {"M": 16, "I": 32}
_VIIRS_DIR = Path(__file__).resolve().parent / "viirs"


def _load_viirs_module(name: str):
    """Load scripts/viirs/<name>.py without the package __init__ (needs cartopy)."""
    import importlib.util
    import types

    full = f"viirs.{name}"
    if full in sys.modules:
        return sys.modules[full]
    if "viirs" not in sys.modules:
        pkg = types.ModuleType("viirs")
        pkg.__path__ = [str(_VIIRS_DIR)]
        sys.modules["viirs"] = pkg
    spec = importlib.util.spec_from_file_location(full, _VIIRS_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full] = mod
    spec.loader.exec_module(mod)
    return mod


def dark_mask(
    band: np.ma.MaskedArray,
    dark_max: float = 0.10,
    region: np.ndarray | None = None,
) -> np.ndarray:
    """Valid pixels with 0 < reflectance < *dark_max* (dark sea), within *region*.

    Exact zeros are excluded: they are "no signal" counts, not sea.
    """
    data = np.ma.getdata(band).astype(np.float64)
    m = ~np.ma.getmaskarray(band) & np.isfinite(data) & (data > 0.0) & (data < dark_max)
    if region is not None:
        m &= region
    return m


def measure(
    band: np.ma.MaskedArray,
    n_detectors: int,
    dark_max: float = 0.10,
    min_dark_px: int = 200,
    dark: np.ndarray | None = None,
) -> dict:
    """Striping amplitude of *band* over its dark (< dark_max) valid pixels.

    Pass ``dark`` (boolean pixel set, normally built from the RAW band with
    ``dark_mask``) to compare methods on the SAME pixels; otherwise a
    correction that moves values across ``dark_max`` would change the sample.
    """
    mask = np.ma.getmaskarray(band)
    data = np.ma.getdata(band).astype(np.float64)
    if dark is None:
        dark = dark_mask(band, dark_max)
    dark = dark & ~mask & np.isfinite(data)
    counts = dark.sum(axis=1)
    sums = np.where(dark, data, 0.0).sum(axis=1)
    row_mean = np.where(counts >= min_dark_px, sums / np.maximum(counts, 1), np.nan)

    win = 4 * n_detectors
    kernel = np.ones(win)
    ok = np.isfinite(row_mean)
    num = np.convolve(np.where(ok, row_mean, 0.0), kernel, mode="same")
    den = np.convolve(ok.astype(float), kernel, mode="same")
    with np.errstate(invalid="ignore", divide="ignore"):
        trend = num / den
    # only rows whose full window is inside the image and mostly valid
    reliable = ok & (den >= 0.9 * win)
    resid = np.where(reliable, row_mean - trend, np.nan)

    det = np.arange(resid.size) % n_detectors
    per_det = np.array(
        [np.nanmean(resid[det == k]) if np.isfinite(resid[det == k]).any() else np.nan
         for k in range(n_detectors)]
    )
    level = float(np.nanmean(row_mean[reliable])) if reliable.any() else float("nan")
    p2p = float(np.nanmax(per_det) - np.nanmin(per_det))
    return {
        "rows_used": int(reliable.sum()),
        "dark_level": level,
        "p2p": p2p,
        "rms": float(np.sqrt(np.nanmean(per_det**2))),
        "p2p_pct": 100.0 * p2p / level if level else float("nan"),
        "per_detector": per_det,
    }


def _fmt(name: str, r: dict) -> str:
    return (
        f"{name:<10} rows={r['rows_used']:6d} dark_level={r['dark_level']:.5f} "
        f"p2p={r['p2p']:.5f} rms={r['rms']:.5f} p2p/level={r['p2p_pct']:.1f}%"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--band", required=True, help="M3, M4, M5, I1, I2, ...")
    ap.add_argument("--sdr-dir", required=True, type=Path)
    ap.add_argument("--dark-max", type=float, default=0.10)
    ap.add_argument(
        "--bbox",
        type=float,
        nargs=4,
        metavar=("LAT_MIN", "LAT_MAX", "LON_MIN", "LON_MAX"),
        help="restrict to a lat/lon box (reads GMTCO/GITCO from --sdr-dir); "
        "Black Sea: 41.5 46.5 28 41.5",
    )
    ap.add_argument(
        "--window",
        type=int,
        nargs=4,
        metavar=("ROW0", "ROW1", "COL0", "COL1"),
        help="restrict to a swath window of the concatenated granules (band pixels)",
    )
    ap.add_argument("--min-dark-px", type=int, default=200,
                    help="minimum dark pixels for a row to count (lower for narrow windows)")
    ap.add_argument("--markdown", action="store_true", help="print a markdown table row")
    args = ap.parse_args()

    ImageRenderer = _load_viirs_module("image_renderer").ImageRenderer
    SDRReader = _load_viirs_module("sdr_reader").SDRReader

    kind, num = args.band[0].upper(), int(args.band[1:])
    n_det = N_DETECTORS[kind]
    files = sorted(args.sdr_dir.glob(f"SV{kind}{num:02d}_*.h5"))
    if not files:
        print(f"no SV{kind}{num:02d}_*.h5 in {args.sdr_dir}", file=sys.stderr)
        return 2
    reader = SDRReader()
    band = np.ma.concatenate([reader.read_reflectance(f) for f in files], axis=0)
    ir = ImageRenderer()
    print(f"{args.band}: {len(files)} granules, shape={band.shape}, n_detectors={n_det}")
    region = None
    if args.bbox:
        geo = _load_viirs_module("geo_reader").GEOReader()
        prefix = "GMTCO" if kind == "M" else "GITCO"
        geo_files = sorted(args.sdr_dir.glob(f"{prefix}_*.h5"))
        if len(geo_files) != len(files):
            print(f"{len(geo_files)} {prefix} files for {len(files)} band files", file=sys.stderr)
            return 2
        read = geo.read_mband if kind == "M" else geo.read_iband
        lats, lons = zip(*[read(f) for f in geo_files])
        lat = np.ma.concatenate(lats, axis=0).filled(np.nan)
        lon = np.ma.concatenate(lons, axis=0).filled(np.nan)
        la0, la1, lo0, lo1 = args.bbox
        region = (lat >= la0) & (lat <= la1) & (lon >= lo0) & (lon <= lo1)
        print(f"bbox {args.bbox}: {int(region.sum())} pixels")
    if args.window:
        r0, r1, c0, c1 = args.window
        win = np.zeros(band.shape, dtype=bool)
        win[r0:r1, c0:c1] = True
        region = win if region is None else region & win
        print(f"window rows {r0}:{r1} cols {c0}:{c1}")
    # Fixed pixel set from the RAW band, shared by raw/old/new.
    dark = dark_mask(band, args.dark_max, region)
    raw = measure(band, n_det, args.dark_max, args.min_dark_px, dark=dark)
    old = measure(ir.destripe_additive(band, n_det), n_det, args.dark_max, args.min_dark_px, dark=dark)
    new = measure(ir.destripe(band, n_det), n_det, args.dark_max, args.min_dark_px, dark=dark)
    for name, r in (("raw", raw), ("old", old), ("new", new)):
        print(_fmt(name, r))
    if args.markdown:
        print(
            f"| {args.band} | {raw['p2p']:.5f} | {old['p2p']:.5f} | {new['p2p']:.5f} "
            f"| {raw['rms']:.5f} | {old['rms']:.5f} | {new['rms']:.5f} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
