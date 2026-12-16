"""NASA render must not bridge time gaps between granules.

Contact #10 (2026-12-13): granule 1 and 2 are separated by an 85 s / ~557 km
hole (CSPP lost the granules in between). The three granules are concatenated
along axis 0, and one ``pcolormesh(shading="auto")`` stretched the two edge
rows ~280 km each into the hole ("vertical smear"). The False colour path drew
one imshow over the whole bbox, bridging it the same way.

Fix: ``_split_along_track`` finds the gap and ``render_nasa`` draws each
contiguous run on its own (thermal: one pcolormesh per run, False colour: one
imshow per run with its own extent).

The tests drive the real ``render_nasa`` with a recording Axes, so they fail if
the render still emits a single mesh/image spanning the hole.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

_VIIRS_DIR = Path(__file__).resolve().parent.parent / "scripts" / "viirs"

ROW_KM = 0.74
GAP_KM = 557.0
KM_PER_DEG = 111.19
MAX_CELL_KM = 100.0  # a drawn run is ~44 km; bridging the gap would give ~600 km


def _load_cartopy_renderer():
    for name in ("cartopy", "cartopy.crs", "cartopy.feature", "cartopy.mpl",
                 "cartopy.mpl.gridliner", "cartopy.io", "cartopy.io.shapereader"):
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)
    sys.modules["cartopy.crs"].PlateCarree = lambda **kw: None
    sys.modules["cartopy.feature"].NaturalEarthFeature = MagicMock()
    sys.modules["cartopy.mpl.gridliner"].LONGITUDE_FORMATTER = MagicMock()
    sys.modules["cartopy.mpl.gridliner"].LATITUDE_FORMATTER = MagicMock()
    sys.modules["cartopy.io.shapereader"].natural_earth = MagicMock()

    if "viirs" not in sys.modules:
        pkg = types.ModuleType("viirs")
        pkg.__path__ = [str(_VIIRS_DIR)]
        sys.modules["viirs"] = pkg
    for sub in ("models", "scan_geometry", "cartopy_renderer"):
        key = f"viirs.{sub}"
        if key in sys.modules and not isinstance(sys.modules[key], MagicMock):
            continue
        spec = importlib.util.spec_from_file_location(key, _VIIRS_DIR / f"{sub}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return sys.modules["viirs.cartopy_renderer"]


def _swath(rows_a=60, rows_b=60, cols=21):
    """Two runs of contiguous rows separated by a 557 km hole."""
    step = ROW_KM / KM_PER_DEG
    n = rows_a + rows_b
    lat1d = np.empty(n)
    lat1d[:rows_a] = 60.0 + step * np.arange(rows_a)
    lat1d[rows_a:] = lat1d[rows_a - 1] + GAP_KM / KM_PER_DEG + step * np.arange(1, rows_b + 1)
    lat = np.repeat(lat1d[:, None], cols, axis=1).astype(np.float32)
    lon = np.tile(np.linspace(10.0, 12.0, cols), (n, 1)).astype(np.float32)
    return lat, lon


def _render(mode, data, lat, lon):
    cr = _load_cartopy_renderer()
    ax = MagicMock()
    fig = MagicMock()
    fig.add_subplot.return_value = ax
    renderer = cr.CartopyRenderer()
    renderer._add_overlays = MagicMock()
    renderer._add_poi_labels = MagicMock()
    meta = MagicMock(datetime_utc="x", orbit_number=1, granule_id="g")
    with patch.object(cr, "plt") as plt_mock:
        plt_mock.figure.return_value = fig
        renderer.render_nasa(data, lat, lon, mode, meta, Path("unused_out.png"))
    return ax, cr


def _lat_span_km(arr):
    a = np.ma.masked_invalid(np.ma.asarray(arr)).compressed()
    return float(a.max() - a.min()) * KM_PER_DEG


def test_thermal_meshes_do_not_span_the_gap(tmp_path):
    lat, lon = _swath()
    band = np.full(lat.shape, 250.0, dtype=np.float32)
    with patch("pathlib.Path.mkdir"):
        ax, _ = _render("Thermal", band, lat, lon)
    calls = ax.pcolormesh.call_args_list
    assert len(calls) == 2, "one pcolormesh per contiguous run expected"
    for call in calls:
        assert _lat_span_km(call.args[1]) < MAX_CELL_KM


def test_false_color_images_do_not_span_the_gap(tmp_path):
    lat, lon = _swath()
    rgb = np.full(lat.shape + (3,), 0.5, dtype=np.float32)
    with patch("pathlib.Path.mkdir"):
        ax, _ = _render("False colour (I1/I2/I3)", rgb, lat, lon)
    # The swath is resampled to ONE lat/lon grid (per-pixel geometry); the hole
    # between the runs must be fully transparent, not interpolated across.
    img = ax.imshow.call_args.args[0]
    y0, y1 = ax.imshow.call_args.kwargs["extent"][2:4]
    row_lat = y0 + (np.arange(img.shape[0]) + 0.5) * (y1 - y0) / img.shape[0]
    empty = (img[..., 3] == 0).all(axis=1)
    longest = run = 0
    for e in empty:
        run = run + 1 if e else 0
        longest = max(longest, run)
    assert longest * (y1 - y0) / img.shape[0] * KM_PER_DEG > 0.8 * GAP_KM
    assert (~empty).sum() * (y1 - y0) / img.shape[0] * KM_PER_DEG < 2 * MAX_CELL_KM


def test_contiguous_swath_is_a_single_segment():
    cr = _load_cartopy_renderer()
    lat, lon = _swath()
    lat = lat[:60]
    lon = lon[:60]
    assert cr._split_along_track(lat, lon) == [(0, 60)]


def test_split_finds_the_gap_row_with_nan_rows_present():
    cr = _load_cartopy_renderer()
    lat, lon = _swath()
    lat[10:12, :] = np.nan  # bow-tie style non-finite rows inside a run
    lon[10:12, :] = np.nan
    assert cr._split_along_track(lat, lon) == [(0, 60), (60, 120)]
