"""False-colour grid must not cut the swath: drawn edge == geolocated edge.

Contact #10 review: the eastern edge of the full-pass false colour is a near
vertical straight line while the western one is curved. Measured on the 8
recovered GITCO granules this is real geometry (east edge column stays within
46.0-47.0E over 41.9-61.5N; the drawn grid matches the GEO extent to within one
cell, <= 0.025 deg, per granule). This test pins that property so a future
bbox clip / thinning / max-distance cut in the resampler would be caught:
every geolocated pixel must land in an opaque cell, and no opaque cell may lie
beyond the pixel extent by more than one cell.
"""

from __future__ import annotations

import numpy as np

from test_render_gap_segments import _load_cartopy_renderer


def _curved_swath(n_rows=400, n_cols=300):
    # west edge strongly curved, east edge almost straight (as measured)
    t = np.linspace(0.0, 1.0, n_rows)[:, None]
    s = np.linspace(0.0, 1.0, n_cols)[None, :]
    lat = 40.0 + 20.0 * t + 4.0 * (1 - s)
    east = 46.0 + 0.5 * t
    west = 10.0 - 25.0 * t
    lon = east + (west - east) * s
    return lat.astype(np.float32), lon.astype(np.float32)


def test_drawn_extent_matches_geolocated_extent():
    cr = _load_cartopy_renderer()
    lat, lon = _curved_swath()
    rgb = np.full(lat.shape + (3,), 0.5, dtype=np.float32)
    rgba, ext = cr._resample_rgb_to_latlon_grid(rgb, lat, lon, [(0, lat.shape[0])])

    ny, nx = rgba.shape[:2]
    res = (ext[1] - ext[0]) / nx
    opaque = rgba[..., 3] > 0
    xs = np.flatnonzero(opaque.any(axis=0))
    ys = np.flatnonzero(opaque.any(axis=1))
    drawn = (ext[0] + xs[0] * res, ext[0] + (xs[-1] + 1) * res,
             ext[2] + ys[0] * res, ext[2] + (ys[-1] + 1) * res)

    assert abs(drawn[0] - lon.min()) <= 2 * res
    assert abs(drawn[1] - lon.max()) <= 2 * res
    assert abs(drawn[2] - lat.min()) <= 2 * res
    assert abs(drawn[3] - lat.max()) <= 2 * res


def test_every_pixel_lands_in_an_opaque_cell():
    cr = _load_cartopy_renderer()
    lat, lon = _curved_swath()
    rgb = np.full(lat.shape + (3,), 0.5, dtype=np.float32)
    rgba, ext = cr._resample_rgb_to_latlon_grid(rgb, lat, lon, [(0, lat.shape[0])])
    ny, nx = rgba.shape[:2]
    res = (ext[1] - ext[0]) / nx
    ix = np.clip(((lon - ext[0]) / res).astype(int), 0, nx - 1)
    iy = np.clip(((lat - ext[2]) / res).astype(int), 0, ny - 1)
    assert (rgba[iy, ix, 3] > 0).all(), "a geolocated pixel was cut by the grid"
