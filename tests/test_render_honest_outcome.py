"""visualize_nasa.main must not report success when a requested product failed.

Contact #10 (job 321f3650): False colour rendered, Thermal raised, and the job
logged "1 succeeded, 1 failed" then exited 0 ("partial success"). A requested
product was missing yet the Batch job showed SUCCEEDED.

Now: any failed product -> exit 1, and the failed product ids are written to
``--failed-products-file`` so render_entrypoint.sh can supersede their stale
files. The entrypoint still uploads the products that succeeded.
"""

from __future__ import annotations

from test_nasa_render_bugs import _load_visualize_nasa


def _argv(tmp_path, failed_file):
    return [
        "--input-dir", str(tmp_path),  # empty: no band/GEO files -> both products fail
        "--output-dir", str(tmp_path / "out"),
        "--contact-id", "cid",
        "--contact-date", "2026/12/13",
        "--enable-geotiff", "false",
        "--enable-destripe", "false",
        "--failed-products-file", str(failed_file),
    ]


def test_all_products_failing_exits_1_and_lists_both(tmp_path):
    vn = _load_visualize_nasa()
    failed = tmp_path / "state" / "failed.txt"

    assert vn.main(_argv(tmp_path, failed)) == 1
    assert failed.read_text().split() == ["false_color", "true_color", "thermal"]


def test_one_failed_product_exits_1_not_partial_success(tmp_path):
    """False colour renders, True colour and Thermal fail (no M files): exit must still be 1."""
    from unittest.mock import MagicMock, patch

    import numpy as np
    import numpy.ma as ma

    vn = _load_visualize_nasa()
    for prefix in ("SVI01", "SVI02", "SVI03", "GITCO"):
        (tmp_path / f"{prefix}_j01_d20261213_b1_t1110294_e1111539_c0.h5").touch()
    band = ma.masked_array(np.full((4, 8), 0.3, dtype=np.float32), mask=False)
    geo = ma.masked_array(np.full((4, 8), 50.0, dtype=np.float32), mask=False)
    failed = tmp_path / "failed.txt"

    def _fake_render(**kw):
        kw["output_path"].parent.mkdir(parents=True, exist_ok=True)
        kw["output_path"].touch()

    with (
        patch.object(vn, "_read_reflectance_concat", return_value=band),
        patch.object(vn, "_read_geo_iband_concat", return_value=(geo, geo)),
        patch.object(vn, "CartopyRenderer", return_value=MagicMock(
            render_nasa=MagicMock(side_effect=_fake_render))),
        patch.object(vn, "MetadataGenerator", return_value=MagicMock(
            generate_nasa=MagicMock(return_value={}))),
        patch.object(vn, "SDRReader", return_value=MagicMock(
            is_night_only=MagicMock(return_value=False))),
    ):
        rc = vn.main(_argv(tmp_path, failed))

    assert (tmp_path / "out" / "viirs_nasa_false_color_cid.png").exists()
    assert rc == 1
    assert failed.read_text().split() == ["true_color", "thermal"]


def test_composite_is_labelled_false_colour_in_title_and_sidecar(tmp_path):
    """The I1/I2/I3 composite is a false colour: mode, title mode and files say so."""
    from unittest.mock import MagicMock, patch

    import numpy as np
    import numpy.ma as ma

    vn = _load_visualize_nasa()
    for prefix in ("SVI01", "SVI02", "SVI03", "GITCO"):
        (tmp_path / f"{prefix}_j01_d20261213_b1_t1110294_e1111539_c0.h5").touch()
    band = ma.masked_array(np.full((4, 8), 0.3, dtype=np.float32), mask=False)
    geo = ma.masked_array(np.full((4, 8), 50.0, dtype=np.float32), mask=False)
    render = MagicMock()
    gen = MagicMock(generate_nasa=MagicMock(return_value={}))

    with (
        patch.object(vn, "_read_reflectance_concat", return_value=band),
        patch.object(vn, "_read_geo_iband_concat", return_value=(geo, geo)),
        patch.object(vn, "CartopyRenderer", return_value=MagicMock(render_nasa=render)),
        patch.object(vn, "MetadataGenerator", return_value=gen),
        patch.object(vn, "SDRReader", return_value=MagicMock(
            is_night_only=MagicMock(return_value=False))),
    ):
        vn.main(_argv(tmp_path, tmp_path / "failed.txt"))

    mode = vn.FALSE_COLOUR_MODE
    assert mode == "False colour (I1/I2/I3)"
    assert render.call_args_list[0].kwargs["mode"] == mode
    assert gen.generate_nasa.call_args_list[0].kwargs["mode"] == mode
    names = [c.kwargs["output_path"].name for c in render.call_args_list]
    assert names == ["viirs_nasa_false_color_cid.png"], "no I1/I2/I3 render may carry the true_color name"
    # the title mode must not be taken for a thermal product by the renderer
    assert not any(k in mode.lower() for k in ("thermal", "ir", "infrared"))
