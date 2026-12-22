"""p2g_render.sh (Polar2Grid side-by-side trial): input contract, loud failure, GPL rule.

The script is run for real under bash with stub ``aws`` / ``polar2grid`` /
``gdal_translate`` binaries on PATH (no AWS, no Polar2Grid needed).
Skipped when no usable bash is available.
"""

from __future__ import annotations

import ast
import os
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SCRIPT = _ROOT / "scripts" / "viirs" / "p2g_render.sh"
_DOCKERFILE = _ROOT / "docker" / "polar2grid" / "Dockerfile"


def _find_bash() -> str | None:
    for c in (r"C:\tools\git\bin\bash.exe", r"C:\Program Files\Git\bin\bash.exe"):
        if os.path.exists(c):
            return c
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    return None


_BASH = _find_bash()
needs_bash = pytest.mark.skipif(_BASH is None, reason="no usable bash")

_AWS_STUB = """#!/bin/bash
echo "aws $*" >> "$STUB_LOG"
exit 0
"""

# STUB_P2G: ok (one tif per requested -p product) | none (exit 0, no file, like the
# real "No product files produced") | empty (0-byte tif, like a killed run) |
# partial (only the first product) | fail (rc 7 after writing files)
_P2G_STUB = """#!/bin/bash
echo "polar2grid $*" >> "$STUB_LOG"
prods=""; prev=""
for a in "$@"; do
  if [ "$prev" = "-p" ]; then prods="$a"; shift_p=1; fi
  prev="$a"
done
# products follow -p until the next option
collect=0; list=()
for a in "$@"; do
  case "$a" in -p) collect=1; continue;; -*) collect=0;; esac
  [ "$collect" = 1 ] && list+=("$a")
done
case "${STUB_P2G:-ok}" in
  none) echo "No product files produced"; exit 0;;
  empty) : > "noaa20_viirs_${list[0]}_20261213_010203_wgs84_fit.tif"; exit 0;;
  partial) echo x > "noaa20_viirs_${list[0]}_20261213_010203_wgs84_fit.tif"; exit 0;;
  fail) echo x > "noaa20_viirs_${list[0]}_20261213_010203_wgs84_fit.tif"; exit 7;;
  *) for p in "${list[@]}"; do echo x > "noaa20_viirs_${p}_20261213_010203_wgs84_fit.tif"; done; exit 0;;
esac
"""

# STUB_DEGEN=<product>: that product decimates to constant colour channels (R=170, G=255,
# like the real night_microphysics defect); every other product varies. Alpha is band 4.
_GDAL_STUB = """#!/bin/bash
echo "gdal_translate $*" >> "$STUB_LOG"
for a in "$@"; do last="$a"; prev2="$prev"; prev="$a"; done
case " $* " in
  *" XYZ "*)
    # Like the real XYZ driver: ONE band per dump ("x y value"), band 1 unless -b N is given.
    src="$prev2"; band=1; pv=""
    for a in "$@"; do [ "$pv" = "-b" ] && band="$a"; pv="$a"; done
    # Band 4 is alpha. STUB_DEGEN=<product> makes the bands in STUB_DEGEN_BANDS (default "1 2",
    # R=170/G=255 like the night_microphysics defect) constant; the other bands vary.
    const=""
    if [ -n "${STUB_DEGEN:-}" ] && [[ "$src" == *"_${STUB_DEGEN}_"* ]]; then
      for cb in ${STUB_DEGEN_BANDS:-1 2}; do [ "$cb" = "$band" ] && const=1; done
    fi
    for i in 1 2 3 4 5 6; do
      case "$band" in
        1) v=$((i * 7)); [ -n "$const" ] && v=170;;
        2) v=$((i * 11)); [ -n "$const" ] && v=255;;
        3) v=$((i * 13)); [ -n "$const" ] && v=9;;
        *) v=255;;
      esac
      echo "$i 0 $v"
    done > "$last"
    echo "7 1 0" >> "$last";;
  *) echo png > "$last";;
esac
exit 0
"""

_GDALINFO_STUB = """#!/bin/bash
echo "gdalinfo $*" >> "$STUB_LOG"
echo "Band 1 Block=10x1 Type=Byte, ColorInterp=Red"
echo "Band 2 Block=10x1 Type=Byte, ColorInterp=Green"
echo "Band 3 Block=10x1 Type=Byte, ColorInterp=Blue"
echo "Band 4 Block=10x1 Type=Byte, ColorInterp=Alpha"
exit 0
"""

# /usr/bin/time -v stand-in: -o FILE, then runs the command and records a max RSS.
_TIME_STUB = """#!/bin/bash
echo "time $*" >> "$STUB_LOG"
shift; shift; out="$1"; shift
"$@"; rc=$?
echo "Maximum resident set size (kbytes): 2048000" > "$out"
exit $rc
"""


_FAMILIES = ("SVM12", "SVM15", "SVM16", "SVDNB", "GMTCO", "GDNBO")


def _make_sdr(sdr_dir: Path, granules=3, omit=()):
    """Fake downloaded SDR/GEO files: one per family per granule (omit = (family, index))."""
    sdr_dir.mkdir(parents=True, exist_ok=True)
    for g in range(granules):
        for fam in _FAMILIES:
            if (fam, g) in omit:
                continue
            (sdr_dir / f"{fam}_j01_d20261213_t01234{g}7_e0124_b1_c2026_noaa_ops.h5").write_text("x")


def _run(tmp_path: Path, *, p2g: str = "ok", extra_env=None, drop=(), omit=(), granules=3, time_stub=True,
         cgroup_peak=True):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    _make_sdr(tmp_path / "in" / "sdr", granules=granules, omit=omit)
    peak = tmp_path / "memory.peak"
    if cgroup_peak:
        peak.write_text("3221225472\n")
    for name, body in (("aws", _AWS_STUB), ("polar2grid", _P2G_STUB), ("gdal_translate", _GDAL_STUB),
                       ("gdalinfo", _GDALINFO_STUB), ("faketime", _TIME_STUB)):
        f = stubs / name
        f.write_text(body, newline="\n")
        f.chmod(0o755)
    log = tmp_path / "calls.log"
    env = {
        **os.environ,
        "PATH": f"{stubs.as_posix()}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": log.as_posix(),
        "STUB_P2G": p2g,
        "P2G_TIME_BIN": (stubs / "faketime").as_posix() if time_stub else (tmp_path / "no-such-time").as_posix(),
        "P2G_CGROUP_PEAK_FILE": peak.as_posix(),
        "RENDER_IN_DIR": (tmp_path / "in").as_posix(),
        "RENDER_OUT_DIR": (tmp_path / "out").as_posix(),
        "RENDER_STATE_DIR": (tmp_path / "state").as_posix(),
        "INPUT_BUCKET": "groundstation-noaa20-sync-output-471112743408",
        "INPUT_PREFIX": "contacts/2026/12/13/cid",
        "CONTACT_ID": "cid",
        "CONTACT_DATE": "2026/12/13",
        "KMS_KEY_ID": "key",
        "ENABLE_GEOTIFF": "true",
        **(extra_env or {}),
    }
    for k in drop:
        env.pop(k, None)
    proc = subprocess.run([_BASH, _SCRIPT.as_posix()], env=env, capture_output=True, text=True, timeout=60)
    calls = log.read_text().splitlines() if log.exists() else []
    return proc, calls, tmp_path / "out"


def _sync_in(calls):
    return [c for c in calls if c.startswith("aws s3 sync s3://") and "/sdr/" in c][0]


def _sync_out(calls):
    return [c for c in calls if c.startswith("aws s3 sync") and "products-p2g" in c]


@needs_bash
def test_input_list_contract(tmp_path):
    proc, calls, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    line = _sync_in(calls)
    assert "s3://groundstation-noaa20-sync-output-471112743408/contacts/2026/12/13/cid/sdr/" in line
    assert "--exclude *" in line
    for pat in ("SVI05*", "SVM07*", "SVM11*", "SVM12*", "SVM15*", "SVM16*",
                "SVDNB*", "GDNBO*", "GMTCO*", "GITCO*"):
        assert f"--include {pat}.h5" in line, pat


@needs_bash
def test_polar2grid_is_separate_cli_full_pass_geotiff(tmp_path):
    proc, calls, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    p2g = [c for c in calls if c.startswith("polar2grid ")][0]
    assert "-r viirs_sdr" in p2g and "-w geotiff" in p2g
    assert p2g.split(" -p ")[1].split(" -f ")[0].split() == ["night_fog", "adaptive_dnb", "m15"]
    assert "night_microphysics" not in p2g and "i05" not in p2g
    assert "--num-granules" not in p2g and "-g " not in p2g  # full pass, no granule cap


@needs_bash
def test_outputs_only_under_products_p2g(tmp_path):
    proc, calls, out_dir = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    outs = _sync_out(calls)
    assert len(outs) == 1
    assert "s3://groundstation-noaa20-sync-output-471112743408/products-p2g/2026/12/13/cid/" in outs[0]
    assert "--sse aws:kms" in outs[0]
    # nothing is ever written under products/ (the production prefix)
    assert not any("/products/" in c for c in calls if c.startswith("aws s3 "))
    names = sorted(p.name for p in out_dir.iterdir())
    assert any(n.endswith(".png") for n in names) and any(n.endswith(".tif") for n in names)
    assert any("ProductsWritten" in c for c in calls)


@needs_bash
@pytest.mark.parametrize("mode,metric", [("ok", "ProductsWritten"), ("none", "VisualizationFailed")])
def test_metrics_publish_contactid_dimension_in_key_value_form(tmp_path, mode, metric):
    """put-metric-data takes `ContactId=<id>`; `Name=ContactId,Value=<id>` stores dims Name/Value."""
    _, calls, _ = _run(tmp_path, p2g=mode)
    line = next(c for c in calls if "put-metric-data" in c and metric in c)
    assert "--dimensions ContactId=cid" in line, line
    assert "Name=" not in line and "Value=" not in line.replace("--value", ""), line


@needs_bash
def test_enable_geotiff_false_uploads_png_only(tmp_path):
    proc, _, out_dir = _run(tmp_path, extra_env={"ENABLE_GEOTIFF": "false"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not list(out_dir.glob("*.tif")) and list(out_dir.glob("*.png"))


@needs_bash
@pytest.mark.parametrize("mode", ["none", "empty"])
def test_no_file_fails_loudly_and_uploads_nothing(tmp_path, mode):
    """Real Polar2Grid exits 0 with 'No product files produced': must be non-zero here."""
    proc, calls, _ = _run(tmp_path, p2g=mode)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert not _sync_out(calls)
    assert not any("ProductsWritten" in c for c in calls)
    assert any("VisualizationFailed" in c for c in calls)


@needs_bash
def test_partial_output_uploads_finished_but_fails(tmp_path):
    proc, calls, _ = _run(tmp_path, p2g="partial")
    assert proc.returncode == 4, proc.stdout + proc.stderr
    assert len(_sync_out(calls)) == 1  # the finished product is kept
    assert any("VisualizationFailed" in c for c in calls)


@needs_bash
def test_polar2grid_nonzero_exit_is_propagated(tmp_path):
    proc, _, _ = _run(tmp_path, p2g="fail")
    assert proc.returncode == 7, proc.stdout + proc.stderr


@needs_bash
def test_missing_required_env_fails(tmp_path):
    proc, calls, _ = _run(tmp_path, drop=("KMS_KEY_ID",))
    assert proc.returncode != 0
    assert not any(c.startswith("polar2grid") for c in calls)


def test_gpl_rule_no_satpy_or_polar2grid_import_in_our_python():
    """GPL-3.0: polar2grid/satpy are only ever run as a separate command."""
    offenders = []
    for sub in ("lambdas", "scripts", "tests", "processing", "postprocessing"):
        for py in (_ROOT / sub).rglob("*.py"):
            if any(part in {"test_env", ".venv", "__pycache__", ".terraform"} for part in py.parts):
                continue
            try:
                tree = ast.parse(py.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module]
                elif (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "__import__"
                      and node.args and isinstance(node.args[0], ast.Constant)):
                    mods = [str(node.args[0].value)]
                if any(m.split(".")[0] in {"satpy", "polar2grid"} for m in mods):
                    offenders.append(f"{py.relative_to(_ROOT)}:{node.lineno}")
    assert not offenders, offenders


def test_gpl_rule_documented_and_script_never_calls_python():
    script = _SCRIPT.read_text(encoding="utf-8")
    docker = _DOCKERFILE.read_text(encoding="utf-8")
    assert "GPL" in script and "separate command" in script
    assert "GPL" in docker and "PRIVATE ECR" in docker and "never import" in docker
    code = [ln for ln in script.splitlines() if not ln.lstrip().startswith("#")]
    assert not any("python" in ln.lower() for ln in code)


def test_dockerfile_pins_and_sets_satpy_data_dir():
    docker = _DOCKERFILE.read_text(encoding="utf-8")
    assert "polar2grid=3.3.0" in docker and "satpy=0.60.0" in docker
    assert "SATPY_DATA_DIR" in docker and "modifiers/CMGDEM.hdf" in docker
    assert "sha256sum -c" in docker


@needs_bash
def test_polar2grid_runs_verbose(tmp_path):
    proc, calls, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    p2g = [c for c in calls if c.startswith("polar2grid ")][0]
    assert p2g.split()[1] == "-v"


@needs_bash
def test_degenerate_product_fails_and_is_not_uploaded(tmp_path):
    """A constant-channel product (night_microphysics-like R=170/G=255) must not ship."""
    proc, calls, out_dir = _run(tmp_path, extra_env={"STUB_DEGEN": "night_fog"})
    assert proc.returncode == 6, proc.stdout + proc.stderr
    names = sorted(p.name for p in out_dir.iterdir())
    assert not any("night_fog" in n for n in names)
    assert any("m15" in n for n in names) and any("adaptive_dnb" in n for n in names)
    assert len(_sync_out(calls)) == 1  # the healthy products are still uploaded
    assert any("VisualizationFailed" in c for c in calls)
    assert "degenerate product night_fog" in proc.stdout


@needs_bash
@pytest.mark.parametrize("bands", ["2", "3"])
def test_degenerate_gate_checks_every_band_not_only_band_1(tmp_path, bands):
    """Band 1 varies, one later band is constant: must be rejected (band-1-only read misses it)."""
    proc, calls, out_dir = _run(tmp_path, extra_env={"STUB_DEGEN": "night_fog", "STUB_DEGEN_BANDS": bands})
    assert proc.returncode == 6, proc.stdout + proc.stderr
    assert f"channel {bands}: 1 distinct value(s)" in proc.stdout
    assert "channel 1: 6 distinct value(s)" in proc.stdout
    assert not any("night_fog" in p.name for p in out_dir.iterdir())


@needs_bash
def test_degenerate_gate_dumps_each_band_separately(tmp_path):
    """Multi-band input with all bands varying is OK; every band is dumped with -b N."""
    proc, calls, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "degenerate product" not in proc.stdout
    for b in (1, 2, 3, 4):
        assert any(c.startswith("gdal_translate") and f"-of XYZ -b {b} " in c for c in calls)


@needs_bash
def test_healthy_products_pass_variation_check(tmp_path):
    proc, _, out_dir = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.count("variation check ok") == 3
    assert len(list(out_dir.glob("*.png"))) == 3


@needs_bash
def test_peak_memory_logged_from_cgroup_and_time(tmp_path):
    proc, calls, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "cgroup memory.peak" in proc.stdout and "3072 MiB" in proc.stdout
    assert "/usr/bin/time -v" in proc.stdout and "2000 MiB" in proc.stdout
    assert any(c.startswith("time -v -o") and " polar2grid " in c for c in calls)


@needs_bash
def test_peak_memory_sources_missing_are_logged_not_fatal(tmp_path):
    proc, _, _ = _run(tmp_path, time_stub=False, cgroup_peak=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.count("not available") == 2


@needs_bash
def test_granule_mismatch_fails_and_product_not_uploaded(tmp_path):
    """Granule 1 has no GMTCO: m15 and night_fog would silently use 2 of 3 granules."""
    proc, calls, out_dir = _run(tmp_path, omit=(("GMTCO", 1),))
    assert proc.returncode == 8, proc.stdout + proc.stderr
    names = sorted(p.name for p in out_dir.iterdir())
    assert not any("m15" in n or "night_fog" in n for n in names)
    assert any("adaptive_dnb" in n for n in names)  # DNB uses GDNBO, complete
    assert "granule mismatch for m15: 2 usable of 3" in proc.stdout
    assert "granule check ok for adaptive_dnb: 3 of 3" in proc.stdout
    assert any("VisualizationFailed" in c for c in calls)


@needs_bash
def test_granule_check_counts_sdr_granules_from_any_family(tmp_path):
    """SDR_GRANULES is the union over all SV*.h5: a granule present only as SVDNB still counts."""
    proc, _, _ = _run(tmp_path, omit=(("SVM15", 2), ("SVM12", 2), ("SVM16", 2), ("GMTCO", 2)))
    assert proc.returncode == 8, proc.stdout + proc.stderr
    assert "SDR granules in input set: 3" in proc.stdout
    assert "granule mismatch for night_fog: 2 usable of 3" in proc.stdout