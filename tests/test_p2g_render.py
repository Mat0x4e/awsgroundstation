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

_GDAL_STUB = """#!/bin/bash
echo "gdal_translate $*" >> "$STUB_LOG"
for a in "$@"; do last="$a"; done
echo png > "$last"
exit 0
"""


def _run(tmp_path: Path, *, p2g: str = "ok", extra_env=None, drop=()):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in (("aws", _AWS_STUB), ("polar2grid", _P2G_STUB), ("gdal_translate", _GDAL_STUB)):
        f = stubs / name
        f.write_text(body, newline="\n")
        f.chmod(0o755)
    log = tmp_path / "calls.log"
    env = {
        **os.environ,
        "PATH": f"{stubs.as_posix()}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": log.as_posix(),
        "STUB_P2G": p2g,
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
    for prod in ("night_microphysics", "night_fog", "adaptive_dnb", "m15", "i05"):
        assert prod in p2g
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
