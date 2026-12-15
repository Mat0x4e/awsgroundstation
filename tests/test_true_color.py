"""True colour (M5 red / M4 green / M3 blue) built from M-band reflectance + GMTCO.

Product id ``true_color``, files ``viirs_nasa_true_color_<contact>.*``. The old
I1/I2/I3 composite that used to carry this name is ``false_color``.

Decisions (see .agents/tasks/viirs-true-colour/decisions.md): 750 m M-bands (no
sharpening), no Rayleigh correction, no cos(sza) division (SDR reflectance is already sun-normalised) and a cut at
85 deg, FIXED piecewise-linear crefl_scaling stretch (never per granule).

These tests fail on the code before this change: ``assemble_true_color``,
``GEOReader.read_solar_zenith_mband`` and the ``true_color`` step of
``visualize_nasa.main`` did not exist.
"""

from __future__ import annotations

import contextlib
import importlib.util
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import h5py
import numpy as np
import numpy.ma as ma
import pytest

from test_false_color_geometry import COLS, ROWS, _curved_swath, _sample
from test_nasa_render_bugs import (
    _VIIRS_DIR,
    _load_image_renderer,
    _load_visualize_nasa,
)
from test_render_gap_segments import _render

# satpy / Polar2Grid crefl_scaling (8-bit knots), written out here independently of the code
_KX = np.array([0, 25, 55, 100, 255]) / 255.0
_KY = np.array([0, 90, 140, 175, 255]) / 255.0
def _stretch(x):
    return np.interp(x, _KX, _KY)


def _ir():
    return _load_image_renderer().ImageRenderer()


def _band(value, shape=(6, 8)):
    return ma.masked_array(np.full(shape, value, dtype=np.float32), mask=False)


def _sza(value, shape=(6, 8)):
    return ma.masked_array(np.full(shape, value, dtype=np.float32), mask=False)


# ---------------------------------------------------------------------------
# Band mapping, normalisation, cut-offs
# ---------------------------------------------------------------------------

def test_band_mapping_is_m5_red_m4_green_m3_blue():
    rgb = _ir().assemble_true_color(_band(0.2), _band(0.4), _band(0.6), _sza(0.0))
    want = _stretch(np.array([0.2, 0.4, 0.6]))
    assert rgb.shape == (6, 8, 3) and rgb.dtype == np.float32
    np.testing.assert_allclose(rgb[0, 0], want, atol=1e-5)
    # a swapped mapping (e.g. M3 as red) would give want[::-1]
    assert rgb[0, 0, 0] < rgb[0, 0, 1] < rgb[0, 0, 2]


def test_sdr_reflectance_is_not_divided_by_cos_solar_zenith():
    # contact #10: the SDR reflectance is already sun-normalised, so the same value
    # gives the same colour at SZA 0 and at SZA 80 (a cos division would saturate it)
    ir = _ir()
    lo = ir.assemble_true_color(_band(0.1), _band(0.1), _band(0.1), _sza(0.0))
    hi = ir.assemble_true_color(_band(0.1), _band(0.1), _band(0.1), _sza(80.0))
    np.testing.assert_allclose(hi[0, 0], lo[0, 0], atol=1e-6)
    np.testing.assert_allclose(hi[0, 0], [_stretch(0.1)] * 3, atol=1e-5)
def test_pixels_past_85_deg_are_dropped():
    ir = _ir()
    keep = ir.assemble_true_color(_band(0.1), _band(0.1), _band(0.1), _sza(84.0))
    assert np.isfinite(keep).all()
    cut = ir.assemble_true_color(_band(0.1), _band(0.1), _band(0.1), _sza(86.0))
    assert np.isnan(cut).all(), "terminator / night pixels must be unusable"
    night = ir.assemble_true_color(_band(0.1), _band(0.1), _band(0.1), _sza(120.0))
    assert np.isnan(night).all()
def test_high_sza_clear_pixel_does_not_clip_and_cloud_stays_brightest():
    """Contact #10 at SZA 80: clear land ~0.15-0.3 must keep texture; cloud ~0.8 is brightest."""
    ir = _ir()
    clear = ir.assemble_true_color(_band(0.15), _band(0.17), _band(0.25), _sza(80.0))[0, 0]
    land2 = ir.assemble_true_color(_band(0.30), _band(0.30), _band(0.35), _sza(80.0))[0, 0]
    cloud = ir.assemble_true_color(_band(0.80), _band(0.80), _band(0.80), _sza(80.0))[0, 0]
    snow = ir.assemble_true_color(_band(1.00), _band(1.00), _band(1.00), _sza(80.0))[0, 0]
    assert (clear < 0.75).all() and (land2 < 0.9).all(), (clear, land2)
    assert (land2 > clear).all(), "two land reflectances stay distinguishable"
    assert (cloud > land2).all() and (snow >= cloud).all()
    assert (cloud > 0.85).all() and (cloud < 1.0).all(), "cloud is bright but not a flat plate"
def test_bright_cloud_range_keeps_texture():
    ir = _ir()
    r = np.linspace(0.5, 0.95, 10, dtype=np.float32)[None, :]
    mk = lambda: ma.masked_array(r.copy(), mask=False)
    out = ir.assemble_true_color(mk(), mk(), mk(), _sza(70.0, (1, 10)))
    assert (np.diff(out[0, :, 0]) > 0.005).all(), "no flat plateau between rho 0.5 and 0.95"
def test_contact10_high_solar_zenith_is_kept():
    """SZA 68-79 deg over much of contact #10's swath must stay drawn."""
    rgb = _ir().assemble_true_color(_band(0.05), _band(0.05), _band(0.05), _sza(75.0))
    assert np.isfinite(rgb).all()


def test_mask_is_union_of_the_three_bands_and_the_solar_zenith():
    ir = _ir()
    m5, m4, m3 = (_band(0.3, (40, 50)) for _ in range(3))
    sza = _sza(30.0, (40, 50))
    m5[3, 4] = ma.masked   # only red missing
    m4[10, 11] = ma.masked  # only green missing
    m3[20, 21] = ma.masked  # only blue missing
    sza[30, 31] = ma.masked  # only the solar angle missing
    rgb = ir.assemble_true_color(m5, m4, m3, sza)
    bad = [(3, 4), (10, 11), (20, 21), (30, 31)]
    for pos in bad:
        assert np.isnan(rgb[pos]).all(), f"{pos}: unusable in all three channels"
    flat = [r * 50 + c for r, c in bad]
    assert np.isfinite(np.delete(rgb.reshape(-1, 3), flat, 0)).all()


def test_stretch_is_fixed_not_per_granule():
    """The same reflectance gives the same colour whatever else is in the granule."""
    ir = _ir()
    rng = np.random.default_rng(3)
    dark = ma.masked_array(rng.random((30, 30)).astype(np.float32) * 0.1, mask=False)
    bright = ma.masked_array(0.5 + rng.random((30, 30)).astype(np.float32) * 0.5, mask=False)
    for a in (dark, bright):
        a[7, 9] = 0.25  # the probe pixel
    sza = _sza(20.0, (30, 30))
    out_dark = ir.assemble_true_color(dark, dark, dark, sza)
    out_bright = ir.assemble_true_color(bright, bright, bright, sza)
    np.testing.assert_allclose(out_dark[7, 9], out_bright[7, 9], atol=1e-6)
    np.testing.assert_allclose(out_dark[7, 9], [_stretch(0.25)] * 3, atol=1e-5)
    # the per-granule percentile stretch of the false colour does NOT have this property
    f_dark = ir.assemble_false_color(dark, dark, dark)
    f_bright = ir.assemble_false_color(bright, bright, bright)
    assert not np.allclose(f_dark[7, 9], f_bright[7, 9], atol=1e-3)


def test_shape_mismatch_is_an_error():
    with pytest.raises(ValueError):
        _ir().assemble_true_color(_band(0.1), _band(0.1), _band(0.1), _sza(10.0, (3, 3)))


# ---------------------------------------------------------------------------
# Per-pixel placement on a curved swath
# ---------------------------------------------------------------------------

def test_curved_swath_pixels_land_at_their_own_lat_lon():
    vn = _load_visualize_nasa()
    lat, lon, _ = _curved_swath()
    r = np.arange(ROWS, dtype=np.float32)[:, None] * np.ones((1, COLS), np.float32)
    c = np.arange(COLS, dtype=np.float32)[None, :] * np.ones((ROWS, 1), np.float32)
    # 0.2..0.8: the display gamma is steep near 0, which would turn the one-cell
    # sampling tolerance into a colour error unrelated to placement
    m5 = ma.masked_array(0.2 + 0.6 * r / ROWS, mask=False)
    m4 = ma.masked_array(0.2 + 0.6 * c / COLS, mask=False)
    m3 = ma.masked_array(np.full((ROWS, COLS), 0.5, np.float32), mask=False)
    rgb = _ir().assemble_true_color(m5, m4, m3, _sza(0.0, (ROWS, COLS)))

    with patch("pathlib.Path.mkdir"):
        ax, _cr = _render(vn.TRUE_COLOUR_MODE, rgb, lat, lon)
    assert ax.imshow.call_count == 1 and ax.pcolormesh.call_count == 0, \
        "an RGB true colour must not be taken for a thermal product"
    img, kwargs = ax.imshow.call_args.args[0], ax.imshow.call_args.kwargs
    got = _sample(img, kwargs, lat[::7, ::7], lon[::7, ::7]).astype(np.float64)
    assert (got[..., 3] == 255).all()
    want = rgb[::7, ::7]
    assert np.abs(got[..., 0] / 255.0 - want[..., 0]).max() < 0.05
    assert np.abs(got[..., 1] / 255.0 - want[..., 1]).max() < 0.05
    opaque = img[..., 3] > 0
    assert 0.2 < opaque.mean() < 0.6, "a curved swath is not an axis-aligned rectangle"


# ---------------------------------------------------------------------------
# GMTCO solar zenith reader
# ---------------------------------------------------------------------------

def _real_geo_reader():
    spec = importlib.util.spec_from_file_location("geo_reader_real", _VIIRS_DIR / "geo_reader.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.GEOReader()


def test_read_solar_zenith_mband_reads_group_and_masks_fill(tmp_path):
    path = tmp_path / "GMTCO_j01_d20261213_t1110294_e1111539_c0.h5"
    sza = np.array([[10.0, 79.5], [120.0, -999.3]], dtype=np.float32)
    with h5py.File(path, "w") as h:
        g = h.create_group("All_Data/VIIRS-MOD-GEO-TC_All")
        g["SolarZenithAngle"] = sza
        g["Latitude"] = np.zeros((2, 2), np.float32)
    out = _real_geo_reader().read_solar_zenith_mband(path)
    assert out.shape == (2, 2)
    assert out.mask.tolist() == [[False, False], [False, True]]
    assert float(out[0, 1]) == pytest.approx(79.5)
    assert float(out[1, 0]) == pytest.approx(120.0), "night angles are valid, cut later"


# ---------------------------------------------------------------------------
# visualize_nasa.main: product wiring, night skip, failure reporting
# ---------------------------------------------------------------------------

def _argv(tmp_path, failed_file, geotiff="false", destripe="false"):
    return [
        "--input-dir", str(tmp_path),
        "--output-dir", str(tmp_path / "out"),
        "--contact-id", "cid",
        "--contact-date", "2026/12/13",
        "--enable-geotiff", geotiff,
        "--enable-destripe", destripe,
        "--failed-products-file", str(failed_file),
    ]


def _touch_m_granule(tmp_path, token="1110294"):
    for prefix in ("SVM03", "SVM04", "SVM05", "GMTCO"):
        (tmp_path / f"{prefix}_j01_d20261213_t{token}_e1111539_c0.h5").touch()


def _patched_main(vn, tmp_path, *, night=False, sza=30.0, geotiff="false", exp=None,
                  destripe="false", renderer=None):
    shape = (12, 16)
    values = {"SVM05": 0.2, "SVM04": 0.4, "SVM03": 0.6}

    def _refl(_reader, files):
        return ma.masked_array(np.full(shape, values[files[0].name[:5]], np.float32), mask=False)

    lat = ma.masked_array(np.linspace(50, 51, shape[0] * shape[1], dtype=np.float32).reshape(shape), mask=False)
    lon = ma.masked_array(np.linspace(5, 6, shape[0] * shape[1], dtype=np.float32).reshape(shape), mask=False)
    render = MagicMock()
    gen = MagicMock(generate_nasa=MagicMock(return_value={}))
    reads = MagicMock(side_effect=_refl)
    failed = tmp_path / "failed.txt"
    with (
        contextlib.ExitStack() as stack,
        patch.object(vn, "_read_reflectance_concat", reads),
        patch.object(vn, "_read_geo_mband_concat", return_value=(lat, lon)),
        patch.object(vn, "_read_solar_zenith_concat", return_value=_sza(sza, shape)),
        patch.object(vn, "CartopyRenderer", return_value=MagicMock(render_nasa=render)),
        patch.object(vn, "MetadataGenerator", return_value=gen),
        patch.object(vn, "GeoTIFFExporter", return_value=exp or MagicMock()),
        patch.object(vn, "SDRReader", return_value=MagicMock(
            is_night_only=MagicMock(return_value=night))),
    ):
        if renderer is not None:
            stack.enter_context(patch.object(vn, "ImageRenderer", return_value=renderer))
        rc = vn.main(_argv(tmp_path, failed, geotiff, destripe))
    return rc, render, gen, reads, failed


def _spy_renderer(vn):
    """Real ImageRenderer whose destripe records its calls and adds 0.01."""
    ir = vn.ImageRenderer()
    calls = []

    def _destripe(band, n_detectors=None):
        calls.append((round(float(ma.getdata(band).flat[0]), 4), n_detectors))
        return ma.masked_array(ma.getdata(band) + np.float32(0.01), mask=ma.getmaskarray(band))

    ir.destripe = _destripe
    return ir, calls


def test_true_color_destripes_m5_m4_m3_with_16_detectors_when_enabled(tmp_path):
    vn = _load_visualize_nasa()
    _touch_m_granule(tmp_path)
    ir, calls = _spy_renderer(vn)
    _rc, render, gen, _reads, _failed = _patched_main(vn, tmp_path, destripe="true", renderer=ir)
    assert sorted(calls) == [(0.2, 16), (0.4, 16), (0.6, 16)], "M5, M4, M3, 16 M-band detectors"
    # the destriped bands (not the raw ones) reach the RGB
    rgb = render.call_args.kwargs["data"]
    want = np.array([0.2, 0.4, 0.6]) + 0.01
    want = _stretch(np.clip(want, 0, 1))
    assert np.allclose(rgb[0, 0], want, atol=1e-4)
    proc = gen.save.call_args.args[0]["processing"]
    assert proc["destripe"].startswith("per-detector histogram matching")


def test_true_color_not_destriped_when_disabled(tmp_path):
    vn = _load_visualize_nasa()
    _touch_m_granule(tmp_path)
    ir, calls = _spy_renderer(vn)
    _rc, _render, gen, _reads, _failed = _patched_main(vn, tmp_path, destripe="false", renderer=ir)
    assert calls == []
    assert gen.save.call_args.args[0]["processing"]["destripe"] == "none"


def test_main_renders_true_color_product_with_m5_m4_m3(tmp_path):
    vn = _load_visualize_nasa()
    _touch_m_granule(tmp_path)
    rc, render, gen, _reads, failed = _patched_main(vn, tmp_path)

    calls = [c.kwargs for c in render.call_args_list]
    assert [c["output_path"].name for c in calls] == ["viirs_nasa_true_color_cid.png"]
    kw = calls[0]
    assert kw["mode"] == vn.TRUE_COLOUR_MODE == "True colour (M5/M4/M3)"
    assert not any(k in kw["mode"].lower() for k in ("thermal", "ir", "infrared"))
    want = np.array([0.2, 0.4, 0.6])
    np.testing.assert_allclose(kw["data"][0, 0], _stretch(want), atol=1e-5)  # R=M5 G=M4 B=M3
    assert gen.generate_nasa.call_args.kwargs["mode"] == vn.TRUE_COLOUR_MODE
    saved = gen.save.call_args.args[0]
    assert saved["processing"]["rayleigh_correction"] == "none"
    assert saved["processing"]["sharpening"] == "none"
    # no I-band / M15 files here: those products fail, true colour does not
    assert failed.read_text().split() == ["false_color", "thermal"]
    assert rc == 1


def test_main_true_color_geotiff_is_a_three_band_rgb_export(tmp_path):
    vn = _load_visualize_nasa()
    _touch_m_granule(tmp_path)
    exp = MagicMock()
    _rc, _render_, gen, _r, _f = _patched_main(vn, tmp_path, geotiff="true", exp=exp)
    kw = exp.export_nasa.call_args.kwargs
    assert kw["data"].shape[-1] == 3
    assert kw["output_path"].name == "viirs_nasa_true_color_cid.tif"
    assert gen.save.call_args.args[0]["geotiff_file"] == "viirs_nasa_true_color_cid.tif"


def test_night_granules_are_skipped_without_error(tmp_path):
    vn = _load_visualize_nasa()
    _touch_m_granule(tmp_path)
    with patch.object(vn, "logger") as log:
        rc, render, _gen, reads, failed = _patched_main(vn, tmp_path, night=True)
    reads.assert_not_called()
    render.assert_not_called()
    assert "true_color" not in failed.read_text().split()
    assert not any("True colour rendering failed" in str(c) for c in log.error.call_args_list)
    assert any("True colour skipped" in str(c) for c in log.info.call_args_list)


def test_daylight_granule_fully_past_the_terminator_is_skipped_not_failed(tmp_path):
    vn = _load_visualize_nasa()
    _touch_m_granule(tmp_path)
    _rc, render, _gen, _reads, failed = _patched_main(vn, tmp_path, sza=95.0)
    render.assert_not_called()
    assert "true_color" not in failed.read_text().split()


def test_missing_m_band_files_is_a_reported_failure(tmp_path):
    vn = _load_visualize_nasa()
    (tmp_path / "SVM03_j01_d20261213_t1110294_e1111539_c0.h5").touch()  # no M4/M5/GMTCO
    failed = tmp_path / "failed.txt"
    assert vn.main(_argv(tmp_path, failed)) == 1
    assert "true_color" in failed.read_text().split()


def test_only_granules_with_all_three_bands_and_geo_are_used(tmp_path):
    vn = _load_visualize_nasa()
    _touch_m_granule(tmp_path, "1110294")
    (tmp_path / "SVM03_j01_d20261213_t1112000_e1113000_c0.h5").touch()  # orphan M3
    seen = []
    shape = (4, 4)
    lat = ma.masked_array(np.full(shape, 50.0, np.float32), mask=False)

    def _refl(_r, files):
        seen.append([f.name for f in files])
        return ma.masked_array(np.full(shape, 0.3, np.float32), mask=False)

    with (
        patch.object(vn, "_read_reflectance_concat", side_effect=_refl),
        patch.object(vn, "_read_geo_mband_concat", return_value=(lat, lat + 1)),
        patch.object(vn, "_read_solar_zenith_concat", return_value=_sza(10.0, shape)),
        patch.object(vn, "CartopyRenderer", return_value=MagicMock()),
        patch.object(vn, "MetadataGenerator", return_value=MagicMock(
            generate_nasa=MagicMock(return_value={}))),
        patch.object(vn, "SDRReader", return_value=MagicMock(
            is_night_only=MagicMock(return_value=False))),
    ):
        vn.main(_argv(tmp_path, tmp_path / "failed.txt"))
    assert all(len(files) == 1 and "t1110294" in files[0] for files in seen), seen


def test_one_failed_product_list_order_is_false_true_thermal(tmp_path):
    vn = _load_visualize_nasa()
    failed = tmp_path / "failed.txt"
    assert vn.main(_argv(tmp_path, failed)) == 1  # empty dir: all three fail
    assert failed.read_text().split() == ["false_color", "true_color", "thermal"]
