"""False colour must be geolocated per pixel, built from jointly valid bands.

Contact #10 (2026-12-13): the False colour PNG drew the curved swath as an
axis-aligned rectangle (granule 1: ~54-61N, 3-48E) because ``imshow(extent=)``
maps the array linearly into a box and ignores per-pixel lat/lon. Colour seams
came from per-band masks that were never combined (one band's fill showed as a
saturated colour) and stripes from a destripe that assumed 16 detectors (the
I-bands have 32) and subtracted the whole column median, then clipped at 0.

These tests fail on the previous code:
* positions: a synthetic curved swath whose colour encodes (row, col); the drawn
  image sampled at each pixel's own lat/lon must give that pixel's colour, and
  the bounding-box corners must be transparent;
* masks: a pixel masked in ONE band is not drawn (NaN / alpha 0);
* destripe: a 32-line detector pattern is removed without crushing the level;
* night: night-only reflectance granules are skipped, not rendered or failed.
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import h5py
import numpy as np
import numpy.ma as ma
import pytest

from test_nasa_render_bugs import (
    _VIIRS_DIR,
    _load_image_renderer,
    _load_visualize_nasa,
)
from test_render_gap_segments import _render

ROWS, COLS = 400, 400
STEP = 0.005  # deg between neighbouring pixels (< grid cell 0.008 deg)


def _curved_swath():
    """A swath bending east by ~4 deg over its length, ~2 deg wide."""
    r = np.arange(ROWS, dtype=np.float64)[:, None]
    c = np.arange(COLS, dtype=np.float64)[None, :]
    lat = 55.0 + STEP * r + 0.0 * c
    lon = 10.0 + 4.0 * (r / ROWS) ** 2 + STEP * c
    rgb = np.empty((ROWS, COLS, 3), dtype=np.float32)
    rgb[..., 0] = r / ROWS
    rgb[..., 1] = c / COLS
    rgb[..., 2] = 0.5
    return lat.astype(np.float32), lon.astype(np.float32), rgb


def _drawn_image():
    lat, lon, rgb = _curved_swath()
    with patch("pathlib.Path.mkdir"):
        ax, _ = _render("False colour (I1/I2/I3)", rgb, lat, lon)
    assert ax.imshow.call_count == 1
    call = ax.imshow.call_args
    return lat, lon, call.args[0], call.kwargs


def _sample(img, kwargs, lat, lon):
    """Pixel of the drawn image under each (lat, lon), honouring origin."""
    x0, x1, y0, y1 = kwargs["extent"]
    ny, nx = img.shape[:2]
    ix = np.clip(((lon - x0) / (x1 - x0) * nx).astype(int), 0, nx - 1)
    iy = np.clip(((lat - y0) / (y1 - y0) * ny).astype(int), 0, ny - 1)
    if kwargs.get("origin", "upper") == "upper":
        iy = ny - 1 - iy
    return img[iy, ix]


def test_drawn_pixels_follow_their_own_lat_lon():
    lat, lon, img, kwargs = _drawn_image()
    got = _sample(img, kwargs, lat[::7, ::7], lon[::7, ::7]).astype(np.float64)
    assert got.shape[-1] == 4, "RGBA expected so empty cells can be transparent"
    assert (got[..., 3] == 255).all(), "every swath pixel's cell must be opaque"
    want_r = (np.arange(ROWS)[::7] / ROWS)[:, None] * np.ones((1, len(range(0, COLS, 7))))
    want_g = (np.arange(COLS)[::7] / COLS)[None, :] * np.ones((len(range(0, ROWS, 7)), 1))
    assert np.abs(got[..., 0] / 255.0 - want_r).max() < 0.05
    assert np.abs(got[..., 1] / 255.0 - want_g).max() < 0.05


def test_swath_is_not_an_axis_aligned_rectangle():
    _, _, img, _ = _drawn_image()
    opaque = img[..., 3] > 0
    # A swath bending east by 4 deg over a 2 deg x 2 deg footprint fills well
    # under 60 % of its bounding box; a rectangle fills 100 %.
    assert 0.2 < opaque.mean() < 0.6
    assert not opaque[0, -1] and not opaque[-1, 0], "bbox corners must be empty"


def test_pixel_masked_in_one_band_is_transparent():
    lat, lon, rgb = _curved_swath()
    rgb[150:230, 150:230, 1] = np.nan  # green missing only (one band's fill)
    with patch("pathlib.Path.mkdir"):
        ax, _ = _render("False colour (I1/I2/I3)", rgb, lat, lon)
    call = ax.imshow.call_args
    got = _sample(call.args[0], call.kwargs, lat[170:210, 170:210], lon[170:210, 170:210])
    assert (got[..., 3] == 0).all()


def test_gap_between_runs_stays_transparent():
    lat, lon, rgb = _curved_swath()
    lat[200:] += 5.0  # 5 deg (~555 km) hole between row 199 and row 200
    with patch("pathlib.Path.mkdir"):
        ax, _ = _render("False colour (I1/I2/I3)", rgb, lat, lon)
    call = ax.imshow.call_args
    img, (x0, x1, y0, y1) = call.args[0], call.kwargs["extent"]
    ny = img.shape[0]
    hole_lat0, hole_lat1 = lat[199].max() + 0.1, lat[200].min() - 0.1
    r0 = int((hole_lat0 - y0) / (y1 - y0) * ny)
    r1 = int((hole_lat1 - y0) / (y1 - y0) * ny)
    assert r1 - r0 > 100
    assert (img[r0:r1, :, 3] == 0).all()


# ---------------------------------------------------------------------------
# Mask combination (image_renderer)
# ---------------------------------------------------------------------------

def test_assemble_false_color_uses_union_of_band_masks():
    ir = _load_image_renderer().ImageRenderer()
    rng = np.random.default_rng(0)
    bands = [ma.masked_array(rng.random((40, 50)).astype(np.float32),
                             mask=np.zeros((40, 50), bool)) for _ in range(3)]
    bands[0][3, 4] = ma.masked   # only R missing
    bands[1][10, 11] = ma.masked  # only G missing
    bands[2][20, 21] = ma.masked  # only B missing
    rgb = ir.assemble_false_color(*bands)
    for pos in [(3, 4), (10, 11), (20, 21)]:
        assert np.isnan(rgb[pos]).all(), f"{pos}: pixel must be unusable in all channels"
    assert np.isfinite(np.delete(rgb.reshape(-1, 3), [3 * 50 + 4, 10 * 50 + 11, 20 * 50 + 21], 0)).all()


# ---------------------------------------------------------------------------
# Destripe: 32 detectors, level preserved
# ---------------------------------------------------------------------------

def test_destripe_removes_32_line_detector_bias_and_keeps_level():
    ir = _load_image_renderer().ImageRenderer()
    rng = np.random.default_rng(1)
    rows, cols = 32 * 20, 64
    scene = 0.4 + 0.02 * rng.standard_normal((rows, cols))
    bias = np.linspace(-0.02, 0.02, 32)
    data = (scene + bias[np.arange(rows) % 32][:, None]).astype(np.float32)
    out = ir.destripe(ma.masked_array(data, mask=np.zeros(data.shape, bool)))

    def spread(a):
        means = np.array([a[k::32].mean() for k in range(32)])
        return float(means.max() - means.min())

    assert spread(data) > 0.035
    assert spread(out.filled(0)) < 0.01, "32-line detector pattern must be removed"
    assert abs(float(out.mean()) - 0.4) < 0.01, "scene level must be preserved"
    assert (out.filled(0) > 0).mean() > 0.99, "must not clip half the image to 0"


# ---------------------------------------------------------------------------
# Night skip
# ---------------------------------------------------------------------------

def _write_sdr(path, status=b"N/A", scale=2.44e-5, fill=False):
    with h5py.File(path, "w") as h:
        gran = h.create_group("Data_Products/VIIRS-I1-SDR/VIIRS-I1-SDR_Gran_0")
        gran.attrs["N_Granule_Status"] = np.array([[status]], dtype="S40")
        grp = h.create_group("All_Data/VIIRS-I1-SDR_All")
        raw = np.full((4, 4), 65535 if fill else 1000, dtype=np.uint16)
        grp["Reflectance"] = raw
        grp["ReflectanceFactors"] = np.array([scale, 0.0], dtype=np.float32)


def _real_sdr_reader():
    import importlib.util
    spec = importlib.util.spec_from_file_location("sdr_reader_real", _VIIRS_DIR / "sdr_reader.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.SDRReader()


def test_is_night_only_detects_night_status_and_fill_factors(tmp_path):
    rd = _real_sdr_reader()
    day, night, fillf = tmp_path / "d.h5", tmp_path / "n.h5", tmp_path / "f.h5"
    _write_sdr(day)
    _write_sdr(night, status=b"100% night for day only product", fill=True)
    _write_sdr(fillf, scale=-999.3, fill=True)
    assert rd.is_night_only(day) is False
    assert rd.is_night_only(night) is True
    assert rd.is_night_only(fillf) is True


def test_drop_night_granules_keeps_aligned_day_granules():
    vn = _load_visualize_nasa()
    names = [f"{p}{i}" for p in ("a", "b", "c", "g") for i in range(3)]
    paths = {n: Path(n) for n in names}
    lists = [[paths[f"{p}{i}"] for i in range(3)] for p in ("a", "b", "c", "g")]
    reader = MagicMock()
    reader.is_night_only.side_effect = lambda f: f.name == "b2"  # granule 2: night
    out = vn._drop_night_granules(reader, *lists)
    assert [len(x) for x in out] == [2, 2, 2, 2]
    assert [f.name for f in out[3]] == ["g0", "g1"], "GEO of the night granule is dropped too"


def test_false_color_skipped_without_failure_when_all_night(tmp_path):
    vn = _load_visualize_nasa()
    ir_mod = _load_image_renderer()
    for prefix in ("SVI01", "SVI02", "SVI03", "GITCO"):
        (tmp_path / f"{prefix}_j01_d20261017_t2049455_e2051000_c0.h5").touch()
    mod = sys.modules["viirs.visualize_nasa"]
    NASAMetadata = sys.modules["viirs.models"].NASAMetadata
    reader = MagicMock(is_night_only=MagicMock(return_value=True))
    read = MagicMock()
    with (
        patch.object(mod, "SDRReader", return_value=reader),
        patch.object(mod, "_read_reflectance_concat", read),
        patch.object(mod, "ImageRenderer", return_value=ir_mod.ImageRenderer()),
        patch.object(mod, "CartopyRenderer", return_value=MagicMock()),
        patch.object(mod, "MetadataGenerator", return_value=MagicMock(
            extract_nasa_metadata=MagicMock(return_value=NASAMetadata()))),
        patch.object(mod, "logger") as log,
    ):
        vn.main(["--input-dir", str(tmp_path), "--output-dir", str(tmp_path / "o"),
                 "--contact-id", "c", "--contact-date", "2026/10/17",
                 "--enable-geotiff", "false", "--enable-destripe", "true"])
    read.assert_not_called()
    assert not any("False colour rendering failed" in str(c) for c in log.error.call_args_list)
