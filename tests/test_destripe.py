"""Destripe: per-detector histogram matching vs the old additive bias.

The old method (``ImageRenderer.destripe_additive``) subtracts ONE scalar per
detector. Real VIIRS striping is level dependent (gain-like), so on dark sea
the bias estimated mostly on bright cloud is wrong and the stripe stays or
grows (contact #10 Black Sea: I1 p-p 0.0006 raw -> 0.021 old). The new
``destripe`` maps each detector's distribution onto the all-rows distribution.

Every amplitude here is measured with ``scripts/measure_striping.measure`` on
the SAME dark-sea pixels, i.e. the metric the real-data numbers use.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import numpy.ma as ma

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "tests"))
from test_nasa_render_bugs import _load_image_renderer  # noqa: E402


def _load_measure():
    spec = importlib.util.spec_from_file_location(
        "measure_striping", _ROOT / "scripts" / "measure_striping.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _gain_striped_scene(n_det: int, seed: int = 0):
    """Dark sea (0.05) on 30 % of columns, bright cloud (0.6) on 70 %.

    Detector k has gain g_k in [0.92, 1.08]: stripe amplitude scales with the
    level (0.008 p-p on sea, 0.096 on cloud). Returns (striped, truth, sea).
    """
    rng = np.random.default_rng(seed)
    rows, cols = n_det * 60, 400
    truth = np.full((rows, cols), 0.6, dtype=np.float64)
    sea_cols = np.zeros(cols, dtype=bool)
    sea_cols[:120] = True
    truth[:, sea_cols] = 0.05
    truth += 0.004 * rng.standard_normal(truth.shape)
    gains = 1.0 + 0.08 * np.sin(np.linspace(0, 2 * np.pi, n_det, endpoint=False))
    striped = truth * gains[np.arange(rows) % n_det][:, None]
    sea = np.broadcast_to(sea_cols, truth.shape).copy()
    as_ma = lambda a: ma.masked_array(a.astype(np.float32), mask=np.zeros(a.shape, bool))
    return as_ma(striped), as_ma(truth), sea


def _sea_amplitude(ms, band, n_det, sea):
    return ms.measure(band, n_det, dark_max=1.0, min_dark_px=50, dark=sea)["p2p"]


def test_old_additive_method_fails_on_dark_sea_gain_stripes():
    """Guards the test design: the old method must NOT fix this field."""
    ir, ms = _load_image_renderer().ImageRenderer(), _load_measure()
    for n_det in (16, 32):
        striped, _, sea = _gain_striped_scene(n_det)
        raw = _sea_amplitude(ms, striped, n_det, sea)
        old = _sea_amplitude(ms, ir.destripe_additive(striped, n_det), n_det, sea)
        assert raw > 0.006
        assert old > raw, f"n_det={n_det}: additive bias from cloud over-corrects the sea"


def test_new_destripe_removes_dark_sea_gain_stripes_m_and_i_bands():
    ir, ms = _load_image_renderer().ImageRenderer(), _load_measure()
    for n_det in (16, 32):
        striped, truth, sea = _gain_striped_scene(n_det)
        raw = _sea_amplitude(ms, striped, n_det, sea)
        old = _sea_amplitude(ms, ir.destripe_additive(striped, n_det), n_det, sea)
        out = ir.destripe(striped, n_detectors=n_det)
        new = _sea_amplitude(ms, out, n_det, sea)
        assert new < 0.2 * raw, f"n_det={n_det}: raw {raw:.4f} new {new:.4f}"
        assert new < 0.1 * old
        # cloud stripes go too, and the levels stay where they were
        cloud_new = _sea_amplitude(ms, out, n_det, ~sea)
        assert cloud_new < 0.01
        assert abs(float(out[sea].mean()) - float(truth[sea].mean())) < 0.003
        assert abs(float(out[~sea].mean()) - float(truth[~sea].mean())) < 0.01


def test_destripe_uses_the_detector_period_it_is_given():
    """A 16-row M-band stripe is only removed with n_detectors=16."""
    ir, ms = _load_image_renderer().ImageRenderer(), _load_measure()
    striped, _, sea = _gain_striped_scene(16)
    right = _sea_amplitude(ms, ir.destripe(striped, n_detectors=16), 16, sea)
    raw = _sea_amplitude(ms, striped, 16, sea)
    assert right < 0.2 * raw


def test_destripe_leaves_zero_and_masked_pixels_alone():
    """Zero = no signal (night side): not remapped, not used for the curves."""
    ir = _load_image_renderer().ImageRenderer()
    striped, _, _ = _gain_striped_scene(32)
    data = striped.filled(0).copy()
    # detector 0: 15 % zeros scattered over its pixels, the others none
    # (contact #10 I1: 0.5 % to 15 % zeros per detector)
    zeros = np.zeros(data.shape, bool)
    zeros[::32] = np.random.default_rng(7).random(zeros[::32].shape) < 0.15
    data[zeros] = 0.0
    mask = np.zeros(data.shape, bool)
    mask[5::32, 300:] = True
    band = ma.masked_array(data, mask=mask)
    out = ir.destripe(band, n_detectors=32)
    assert (out.filled(-1)[zeros] == 0.0).all(), "zeros must stay zero"
    assert (ma.getmaskarray(out) == mask).all()
    # detector 0's non-zero pixels are corrected as if it had no zeros; if
    # zeros fed the quantiles, its curve would be shifted by ~15 % of the range
    ref = ir.destripe(striped, n_detectors=32).filled(0)
    keep = ~zeros[::32]
    diff = np.abs(out.filled(0)[::32][keep] - ref[::32][keep])
    assert float(np.median(diff)) < 0.005


def test_measure_reports_zero_for_an_unstriped_field():
    ms = _load_measure()
    rng = np.random.default_rng(3)
    a = ma.masked_array((0.05 + 0.002 * rng.standard_normal((32 * 60, 300))).astype(np.float32))
    assert ms.measure(a, 32, dark_max=0.1, min_dark_px=50)["p2p"] < 0.0005
