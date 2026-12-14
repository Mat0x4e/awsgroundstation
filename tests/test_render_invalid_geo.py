"""Thermal render must survive invalid (fill/NaN) geolocation rows.

Contact #10 (2026-12-13): once the 8 granules were recovered, GMTCO of granules
2 and 6 carried a whole fill scan at the tail (last 16 M-band rows, all 3200
columns < -900). visualize_nasa turns fill into NaN and matplotlib's
``pcolormesh`` then raised "x and y arguments ... cannot have non-finite values
or be of type numpy.ma.MaskedArray with masked values": the thermal product
failed. Masking the coordinates does not help (masked arrays are rejected too).

Fix: rows with any non-finite coordinate are removed and each valid run is its
own mesh, so no cell is stretched across the invalid rows.

Driven through the real ``render_nasa`` with a recording Axes whose
``pcolormesh`` enforces matplotlib's real rule.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from test_render_gap_segments import KM_PER_DEG, ROW_KM, _load_cartopy_renderer


def _granules(n_good_a=40, n_bad=16, n_good_b=40, cols=9):
    """Two valid runs separated by ``n_bad`` fill rows (NaN lat/lon)."""
    step = ROW_KM / KM_PER_DEG
    n = n_good_a + n_bad + n_good_b
    lat1d = 60.0 + step * np.arange(n)
    lat = np.repeat(lat1d[:, None], cols, axis=1).astype(np.float32)
    lon = np.tile(np.linspace(10.0, 12.0, cols), (n, 1)).astype(np.float32)
    lat[n_good_a:n_good_a + n_bad] = np.nan
    lon[n_good_a:n_good_a + n_bad] = np.nan
    band = np.full(lat.shape, 250.0, dtype=np.float32)
    return lat, lon, band


def _strict_pcolormesh(lon, lat, band, **kw):
    """Same contract as matplotlib: coordinates must be finite and unmasked."""
    for name, a in (("x", lon), ("y", lat)):
        if isinstance(a, np.ma.MaskedArray) and np.ma.is_masked(a):
            raise ValueError(f"{name} arguments cannot be MaskedArray with masked values")
        if not np.isfinite(np.asarray(a, dtype=float)).all():
            raise ValueError(f"{name} arguments cannot have non-finite values")
    return MagicMock()


def _render_thermal(lat, lon, band):
    cr = _load_cartopy_renderer()
    ax = MagicMock()
    ax.pcolormesh.side_effect = _strict_pcolormesh
    fig = MagicMock()
    fig.add_subplot.return_value = ax
    renderer = cr.CartopyRenderer()
    renderer._add_overlays = MagicMock()
    renderer._add_poi_labels = MagicMock()
    meta = MagicMock(datetime_utc="x", orbit_number=1, granule_id="g")
    with patch.object(cr, "plt") as plt_mock, patch("pathlib.Path.mkdir"):
        plt_mock.figure.return_value = fig
        renderer.render_nasa(band, lat, lon, "Thermal", meta, Path("unused_out.png"))
    return ax


def test_thermal_with_invalid_geo_rows_renders_each_valid_run():
    lat, lon, band = _granules()
    ax = _render_thermal(lat, lon, band)

    calls = ax.pcolormesh.call_args_list
    assert len(calls) == 2, "one mesh per valid run, none across the invalid rows"
    rows = sorted(c.args[1].shape[0] for c in calls)
    assert rows == [40, 40]
    for c in calls:
        assert np.isfinite(np.asarray(c.args[0], dtype=float)).all()
        assert np.isfinite(np.asarray(c.args[1], dtype=float)).all()


def test_no_mesh_cell_spans_the_invalid_rows():
    lat, lon, band = _granules(n_bad=16)
    ax = _render_thermal(lat, lon, band)
    # 16 invalid rows ~ 12 km; a run is 40 rows ~ 29 km. A mesh spanning the
    # hole would cover ~ 70 km.
    for c in ax.pcolormesh.call_args_list:
        span = (np.nanmax(c.args[1]) - np.nanmin(c.args[1])) * KM_PER_DEG
        assert span < 40.0


def test_partially_invalid_row_is_dropped_whole():
    lat, lon, band = _granules(n_bad=0, n_good_a=30, n_good_b=30)
    lon[10, 3] = np.nan  # a single bad pixel
    ax = _render_thermal(lat, lon, band)
    rows = sorted(c.args[1].shape[0] for c in ax.pcolormesh.call_args_list)
    assert rows == [10, 49]


def test_all_rows_invalid_raises_instead_of_drawing_nothing_silently():
    cr = _load_cartopy_renderer()
    lat = np.full((20, 5), np.nan, dtype=np.float32)
    with pytest.raises(ValueError):
        _render_thermal(lat, lat.copy(), np.full(lat.shape, 250.0, dtype=np.float32))
    assert cr._split_at_invalid_rows(lat, lat, [(0, 20)]) == []


def test_split_at_invalid_rows_keeps_runs_inside_each_segment():
    cr = _load_cartopy_renderer()
    lat = np.ones((12, 3), dtype=np.float32)
    lon = np.ones((12, 3), dtype=np.float32)
    lat[4:6] = np.nan
    assert cr._split_at_invalid_rows(lat, lon, [(0, 12)]) == [(0, 4), (6, 12)]
    # an existing time-gap cut is preserved
    assert cr._split_at_invalid_rows(lat, lon, [(0, 8), (8, 12)]) == [(0, 4), (6, 8), (8, 12)]
