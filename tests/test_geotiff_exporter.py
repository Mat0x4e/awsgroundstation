"""Tests for GeoTIFFExporter.export_nasa -- single-band and 3-band RGB.

Root-caused bug: NASA False colour GeoTIFF is never written.
  GeoTIFFExporter.export_nasa only supported SINGLE-BAND swath data. For NASA
  False colour, visualize_nasa.py calls export_nasa with rgb_data of shape
  (H, W, 3) and lat/lon of shape (H, W). The old code did
  ``np.asarray(data).ravel()`` which flattened the RGB cube to 3*H*W elements,
  so the finite-mask ``isfinite(data) & isfinite(lat) & ...`` raised a
  shape/broadcast error. visualize_nasa.py swallowed the failure in a
  best-effort try/except, so PNG + JSON were written but no .tif -- while the
  sidecar still advertised ``geotiff_file``.

Test strategy (mirrors tests/test_nasa_render_bugs.py):
  * geotiff_exporter.py is pure numpy/rasterio/scipy -- imported via importlib
    without triggering the full viirs package init.
  * Small synthetic arrays (20x30) with a smooth lat/lon ramp so
    LinearNDInterpolator has enough non-coplanar points to triangulate.

  1. Single-band (H, W) -> 1-band GeoTIFF (thermal regression guard).
  2. Three-band (H, W, 3) RGB -> 3-band GeoTIFF. FAILS against the old code
     (raises); passes after the fix -- the regression gate for this bug.
  3. RGB path tolerates non-finite (masked -> NaN) lat/lon pixels without raising.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

rasterio = pytest.importorskip("rasterio")
pytest.importorskip("scipy")

# ---------------------------------------------------------------------------
# Repo root / helper paths
# ---------------------------------------------------------------------------
_ROOT = Path(__file__).resolve().parent.parent
_VIIRS_DIR = _ROOT / "scripts" / "viirs"


# ---------------------------------------------------------------------------
# Utility: load a single viirs module without triggering the full package init
# (same pattern as tests/test_nasa_render_bugs.py::_load_viirs_module)
# ---------------------------------------------------------------------------

def _load_viirs_module(name: str):
    """Import scripts/viirs/<name>.py without triggering the full package init."""
    full_name = f"viirs.{name}"
    if full_name in sys.modules and not isinstance(sys.modules[full_name], MagicMock):
        return sys.modules[full_name]

    if "viirs" not in sys.modules:
        pkg = types.ModuleType("viirs")
        pkg.__path__ = [str(_VIIRS_DIR)]
        sys.modules["viirs"] = pkg

    spec = importlib.util.spec_from_file_location(full_name, _VIIRS_DIR / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_exporter_cls():
    # geotiff_exporter imports ``from .models import BoundingBox`` -- load models
    # first so the relative import resolves inside the lightweight viirs package.
    _load_viirs_module("models")
    mod = _load_viirs_module("geotiff_exporter")
    return mod.GeoTIFFExporter


# ---------------------------------------------------------------------------
# Synthetic swath fixtures: smooth lat/lon ramp (non-coplanar) so the
# Delaunay triangulation in LinearNDInterpolator is well defined.
# ---------------------------------------------------------------------------

def _ramp_geo(h: int = 20, w: int = 30):
    """Return (lat, lon) ramps of shape (H, W) over a small geographic box."""
    lat_vec = np.linspace(40.0, 42.0, h)
    lon_vec = np.linspace(2.0, 5.0, w)
    lon, lat = np.meshgrid(lon_vec, lat_vec)
    return lat.astype(np.float64), lon.astype(np.float64)


# ===========================================================================
# Test 1 -- single-band regression guard (thermal path unchanged)
# ===========================================================================

def test_export_nasa_single_band_writes_one_band(tmp_path):
    """Single-band (H, W) swath -> 1-band float32 EPSG:4326 GeoTIFF."""
    GeoTIFFExporter = _load_exporter_cls()
    exporter = GeoTIFFExporter()

    lat, lon = _ramp_geo(20, 30)
    # Smooth scalar field (e.g. brightness temperature).
    data = (280.0 + lat).astype(np.float32)

    out = tmp_path / "thermal.tif"
    result = exporter.export_nasa(data=data, lat=lat, lon=lon, output_path=out)

    assert result == out
    assert out.exists()
    with rasterio.open(out) as ds:
        assert ds.count == 1
        assert ds.crs.to_epsg() == 4326
        assert ds.width > 0 and ds.height > 0
        assert ds.dtypes[0] == "float32"


# ===========================================================================
# Test 2 -- 3-band RGB (THE regression gate for the bug)
# ===========================================================================

def test_export_nasa_rgb_writes_three_bands(tmp_path):
    """Three-band (H, W, 3) RGB swath -> 3-band float32 EPSG:4326 GeoTIFF.

    FAILS against the pre-fix code (ravel() mismatched data vs lat/lon lengths
    raised a shape error); PASSES after export_nasa handles (H, W, 3).
    """
    GeoTIFFExporter = _load_exporter_cls()
    exporter = GeoTIFFExporter()

    lat, lon = _ramp_geo(20, 30)
    h, w = lat.shape
    # Distinct smooth channels so interpolation has real structure per band.
    r = (lat - 40.0) / 2.0
    g = (lon - 2.0) / 3.0
    b = ((lat - 40.0) + (lon - 2.0)) / 5.0
    rgb = np.stack([r, g, b], axis=-1).astype(np.float32)
    assert rgb.shape == (h, w, 3)

    out = tmp_path / "false_color.tif"
    result = exporter.export_nasa(data=rgb, lat=lat, lon=lon, output_path=out)

    assert result == out
    assert out.exists()
    with rasterio.open(out) as ds:
        assert ds.count == 3
        assert ds.crs.to_epsg() == 4326
        assert ds.width > 0 and ds.height > 0
        assert all(dt == "float32" for dt in ds.dtypes)


# ===========================================================================
# Test 3 -- RGB path tolerates non-finite (masked -> NaN) pixels
# ===========================================================================

def test_export_nasa_rgb_handles_nonfinite_pixels(tmp_path):
    """RGB export must not raise when some lat/lon/channel pixels are NaN.

    visualize_nasa.py fills masked swath pixels with np.nan before calling
    export_nasa, so non-finite pixels are the normal case.
    """
    GeoTIFFExporter = _load_exporter_cls()
    exporter = GeoTIFFExporter()

    lat, lon = _ramp_geo(20, 30)
    r = (lat - 40.0) / 2.0
    g = (lon - 2.0) / 3.0
    b = ((lat - 40.0) + (lon - 2.0)) / 5.0
    rgb = np.stack([r, g, b], axis=-1).astype(np.float32)

    # Punch holes: masked geolocation and masked channel values -> NaN.
    lat[0, 0] = np.nan
    lon[1, 2] = np.nan
    rgb[5, 5, :] = np.nan
    rgb[7, 8, 1] = np.nan  # a single channel non-finite -> whole pixel dropped

    out = tmp_path / "false_color_nan.tif"
    # Must not raise.
    result = exporter.export_nasa(data=rgb, lat=lat, lon=lon, output_path=out)

    assert out.exists()
    with rasterio.open(result) as ds:
        assert ds.count == 3
        assert ds.crs.to_epsg() == 4326


# ===========================================================================
# Memory bounds (contact #10, 2026-12-13: render job SIGKILLed, rc 137, in the
# GeoTIFF export of a wide high-latitude 3-granule I-band swath).
#
# Root cause: export_nasa triangulated EVERY valid swath pixel (~29.5 M points
# for 3 I-band granules). scipy/qhull Delaunay costs ~650-750 B per point
# (measured), i.e. ~20 GiB > the 16 GiB container. The fix thins the swath to
# MAX_TRIANGULATION_POINTS before triangulating, caps the output grid and
# writes it strip by strip.
# ===========================================================================

_WIDE_LAT = (53.831, 81.603)
_WIDE_LON = (-36.639, 65.006)


class _Stop(Exception):
    """Raised by the spy interpolator to end the export right after construction."""


def _wide_swath(h: int, w: int):
    rr, cc = np.meshgrid(np.linspace(0, 1, h), np.linspace(0, 1, w), indexing="ij")
    lat = (_WIDE_LAT[0] + (_WIDE_LAT[1] - _WIDE_LAT[0]) * rr).astype(np.float32)
    lon = (_WIDE_LON[0] + (_WIDE_LON[1] - _WIDE_LON[0]) * cc).astype(np.float32)
    rgb = np.stack([rr, cc, rr * cc], axis=-1).astype(np.float32)
    return lat, lon, rgb


def test_wide_polar_swath_triangulates_at_most_the_point_budget(tmp_path, monkeypatch):
    """5.8 M-point wide polar swath: Delaunay input must stay within the budget.

    FAILS against the old code, which passed all ~5.8 M valid points to
    LinearNDInterpolator (=> ~29.5 M for the real 3-granule swath => OOM).
    """
    import scipy.interpolate

    seen = {}

    class SpyInterp:
        def __init__(self, points, values):
            seen["n_points"] = len(points)
            raise _Stop

    monkeypatch.setattr(scipy.interpolate, "LinearNDInterpolator", SpyInterp)
    Exporter = _load_exporter_cls()
    lat, lon, rgb = _wide_swath(2400, 2400)
    budget = getattr(Exporter, "MAX_TRIANGULATION_POINTS", 3_000_000)  # old code: no attr, same bound
    assert lat.size > budget

    with pytest.raises(_Stop):
        Exporter().export_nasa(rgb, lat, lon, tmp_path / "wide.tif")

    assert seen["n_points"] <= budget
    assert seen["n_points"] > 0.5 * budget  # not over-thinned


def test_wide_polar_bbox_grid_and_peak_estimate_fit_16gib():
    """Grid planning for the real contact-10 bbox and 29.5 M points stays small."""
    Exporter = _load_exporter_cls()
    res, width, height = Exporter.plan_grid(*_WIDE_LON, *_WIDE_LAT)

    assert width * height <= Exporter.MAX_GRID_PIXELS
    assert res >= Exporter.NASA_RESOLUTION_DEG
    # 3 I-band granules (6400 x 1536 each), 3 bands
    peak = Exporter.estimate_peak_bytes(3 * 6400 * 1536, 3, width)
    assert peak < 4 * 2**30, f"estimated peak {peak / 2**30:.1f} GiB"
    # the old behaviour (every point triangulated) would be ~20 GiB
    assert 3 * 6400 * 1536 * 700 > 16 * 2**30


def test_grid_is_coarsened_when_it_would_exceed_the_cap():
    Exporter = _load_exporter_cls()

    class Small(Exporter):
        MAX_GRID_PIXELS = 10_000

    res, width, height = Small.plan_grid(0.0, 10.0, 0.0, 5.0)
    assert width * height <= 10_000
    assert res > Small.NASA_RESOLUTION_DEG


def test_thinned_and_stripwise_export_is_georeferenced_and_north_up(tmp_path):
    """Thinning + windowed strip writes keep extent, orientation and values.

    data == latitude (linear), so linear interpolation is exact: every output
    row must equal the latitude of that row's pixel centre, north at the top.
    """
    Exporter = _load_exporter_cls()

    class Tight(Exporter):
        MAX_TRIANGULATION_POINTS = 400  # force thinning of the 60x80 swath
        QUERY_BUDGET = 300  # force many strips

    h, w = 60, 80
    lat_vec = np.linspace(40.0, 42.0, h)
    lon_vec = np.linspace(2.0, 5.0, w)
    lon, lat = np.meshgrid(lon_vec, lat_vec)
    out = tmp_path / "ramp.tif"
    Tight().export_nasa(data=lat.astype(np.float32), lat=lat, lon=lon, output_path=out)

    assert not out.with_name(out.name + ".part").exists()
    with rasterio.open(out) as ds:
        b = ds.bounds
        assert (b.left, b.right) == pytest.approx((2.0, 5.0))  # last col kept by thinning
        assert (b.bottom, b.top) == pytest.approx((40.0, 42.0))
        arr = ds.read(1)
        centres = b.top - (np.arange(ds.height) + 0.5) * (b.top - b.bottom) / ds.height
        inside = np.isfinite(arr)
        assert inside.mean() > 0.95
        err = np.abs(arr - centres[:, None])[inside]
        assert err.max() < 1e-3
        assert arr[0, ds.width // 2] > arr[-1, ds.width // 2]  # north up


def test_failed_export_leaves_no_tif(tmp_path, monkeypatch):
    """A failure mid-export must not leave a truncated product at output_path."""
    import scipy.interpolate

    class Boom:
        def __init__(self, points, values):
            pass

        def __call__(self, gx, gy):
            raise RuntimeError("boom")

    monkeypatch.setattr(scipy.interpolate, "LinearNDInterpolator", Boom)
    Exporter = _load_exporter_cls()
    lat, lon = _ramp_geo(20, 30)
    out = tmp_path / "x.tif"
    with pytest.raises(RuntimeError):
        Exporter().export_nasa((lat).astype(np.float32), lat, lon, out)
    assert not out.exists()


# ===========================================================================
# Footprint mask (contact #11 thermal GeoTIFF had ~13 M valid cells in
# straight-edged wedges outside the real swath: LinearNDInterpolator fills
# the whole convex hull of the input points, a curved polar swath is far
# from convex).
# ===========================================================================

def _curved_swath(n_along: int = 200, n_across: int = 40):
    """Annular-sector swath (rho 8..12 deg, phi 0..120 deg): concave hull."""
    rho = np.linspace(8.0, 12.0, n_across)
    phi = np.radians(np.linspace(0.0, 120.0, n_along))
    rr, pp = np.meshgrid(rho, phi)  # (n_along, n_across)
    lon = rr * np.cos(pp)
    lat = rr * np.sin(pp)
    data = (250.0 + rr * 3.0).astype(np.float32)  # smooth BT-like field
    return lat, lon, data


def _read_tif(path):
    with rasterio.open(path) as ds:
        arr = ds.read(1)
        t = ds.transform
    return arr, t


def _cell_centres(arr, t):
    rows, cols = np.nonzero(np.isfinite(arr))
    lon = t.c + (cols + 0.5) * t.a
    lat = t.f + (rows + 0.5) * t.e
    return lon, lat


def _value_at(arr, t, lon, lat):
    col = int((lon - t.c) / t.a)
    row = int((lat - t.f) / t.e)
    return arr[row, col]


@pytest.mark.parametrize("max_points", [None, 2000])
def test_no_valid_cells_outside_a_curved_swath(tmp_path, max_points):
    """Every valid output cell must lie next to a real input pixel.

    FAILS on the old code: the hull fill leaves ~all of the hollow inside the
    arc (and the chord wedge) valid, hundreds of pixel spacings from any input.
    """
    from scipy.spatial import cKDTree

    Exporter = _load_exporter_cls()
    if max_points is not None:
        class Exporter(Exporter):  # force the thinning path (8000 -> ~2000 pts)
            MAX_TRIANGULATION_POINTS = max_points

    lat, lon, data = _curved_swath()
    out = tmp_path / "curved.tif"
    Exporter().export_nasa(data=data, lat=lat, lon=lon, output_path=out)
    arr, t = _read_tif(out)

    vlon, vlat = _cell_centres(arr, t)
    dist, _ = cKDTree(np.column_stack((lon.ravel(), lat.ravel()))).query(
        np.column_stack((vlon, vlat))
    )
    # input spacing is <= ~0.13 deg (along-track, rho=12); allow 0.3 deg
    # (thinned runs: the stride-2 spacing is ~0.26 deg).
    limit = 0.3 if max_points else 0.15
    assert dist.max() < limit, f"valid cell {dist.max():.2f} deg from any input pixel"

    # Hollow of the arc and chord wedge are nodata ...
    assert np.isnan(_value_at(arr, t, 0.0, 4.0))
    assert np.isnan(_value_at(arr, t, 3.0, 3.0))
    # ... the swath interior is still valid and correct (data = 250 + 3 rho).
    for ang in (10.0, 60.0, 110.0):
        a = np.radians(ang)
        v = _value_at(arr, t, 10.0 * np.cos(a), 10.0 * np.sin(a))
        assert v == pytest.approx(280.0, abs=0.5)


def test_footprint_keeps_swath_interior_complete(tmp_path):
    """The mask must not eat the swath: nearly all cells inside it stay valid."""
    Exporter = _load_exporter_cls()
    lat, lon, data = _curved_swath()
    out = tmp_path / "curved.tif"
    Exporter().export_nasa(data=data, lat=lat, lon=lon, output_path=out)
    arr, t = _read_tif(out)

    rows, cols = np.mgrid[0 : arr.shape[0], 0 : arr.shape[1]]
    glon = t.c + (cols + 0.5) * t.a
    glat = t.f + (rows + 0.5) * t.e
    rho = np.hypot(glon, glat)
    phi = np.degrees(np.arctan2(glat, glon))
    # strictly inside the sector, 0.1 deg away from every edge
    inside = (rho > 8.1) & (rho < 11.9) & (phi > 1.0) & (phi < 119.0)
    assert inside.sum() > 10_000
    assert np.isfinite(arr[inside]).mean() > 0.999
