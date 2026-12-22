"""render_entrypoint.sh: finished products must survive a later renderer failure.

Observed live (contact #10, 2026-12-13): visualize_nasa.py was SIGKILLed (rc 137,
OOM) in the GeoTIFF step AFTER the False colour PNG was written. The entrypoint
did ``exit $RENDER_RC`` before the S3 sync, so the PNG was lost with the container.

The script is run for real under bash with stub ``aws`` / ``python3`` binaries
on PATH (no AWS access). Directories are redirected with RENDER_*_DIR.
Skipped when no usable bash is available (e.g. a bare Windows box).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "viirs" / "render_entrypoint.sh"


def _find_bash() -> str | None:
    candidates = [r"C:\tools\git\bin\bash.exe", r"C:\Program Files\Git\bin\bash.exe"]
    for c in candidates:
        if os.path.exists(c):
            return c
    found = shutil.which("bash")
    # Windows' system32\bash.exe is WSL (different path semantics) -- not usable.
    if found and "system32" not in found.lower():
        return found
    return None


_BASH = _find_bash()
pytestmark = pytest.mark.skipif(_BASH is None, reason="no usable bash")

_AWS_STUB = """#!/bin/bash
echo "aws $*" >> "$STUB_LOG"
if [ "$1 $2" = "s3 ls" ]; then
  if [ -n "${STUB_LS_FILE:-}" ] && [ -f "$STUB_LS_FILE" ]; then cat "$STUB_LS_FILE"; else echo a; echo b; fi
fi
exit 0
"""

_PY_STUB = """#!/bin/bash
echo "python3 $*" >> "$STUB_LOG"
mkdir -p "$RENDER_OUT_DIR"
if [ -n "${STUB_FILES:-}" ]; then
  for n in $STUB_FILES; do : > "$RENDER_OUT_DIR/$n"; done
elif [ "${STUB_WRITE:-1}" = "1" ]; then
  : > "$RENDER_OUT_DIR/false_color.png"
  : > "$RENDER_OUT_DIR/false_color.json"
fi
# visualize_nasa.py contract: --failed-products-file <path> gets one id per line
prev=""
for a in "$@"; do
  if [ "$prev" = "--failed-products-file" ] && [ -n "${STUB_FAILED+x}" ]; then
    mkdir -p "$(dirname "$a")"; : > "$a"
    for p in $STUB_FAILED; do echo "$p" >> "$a"; done
  fi
  prev="$a"
done
if [ "${STUB_PART:-0}" = "1" ]; then : > "$RENDER_OUT_DIR/false_color.tif.part"; fi
exit "${STUB_RC:-0}"
"""


def _run(tmp_path: Path, *, rc: int, write: bool = True, part: bool = False, extra_env=None):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in (("aws", _AWS_STUB), ("python3", _PY_STUB)):
        f = stubs / name
        f.write_text(body, newline="\n")
        f.chmod(0o755)
    log = tmp_path / "calls.log"
    out_dir = tmp_path / "out"
    env = {
        **os.environ,
        "PATH": f"{stubs.as_posix()}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": log.as_posix(),
        "STUB_RC": str(rc),
        "STUB_WRITE": "1" if write else "0",
        "STUB_PART": "1" if part else "0",
        "RENDER_IN_DIR": (tmp_path / "in").as_posix(),
        "RENDER_OUT_DIR": out_dir.as_posix(),
        "RENDER_SCRIPTS_DIR": "/opt/scripts",
        "RENDER_BRANCH": "nasa",
        "INPUT_BUCKET": "bkt",
        "INPUT_PREFIX": "contacts/2026/12/13/cid",
        "CONTACT_ID": "cid",
        "CONTACT_DATE": "2026/12/13",
        "KMS_KEY_ID": "key",
        "ENABLE_GEOTIFF": "true",
        "ENABLE_DESTRIPE": "true",
        "RENDER_STATE_DIR": (tmp_path / "state").as_posix(),
        **(extra_env or {}),
    }
    proc = subprocess.run(
        [_BASH, _SCRIPT.as_posix()], env=env, capture_output=True, text=True, timeout=60
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return proc, calls, out_dir


def _uploads(calls):
    return [c for c in calls if c.startswith("aws s3 sync") and "products/" in c]


def test_renderer_killed_after_png_still_uploads_png_and_fails_job(tmp_path):
    """rc=137 (OOM) after PNG+JSON were written: upload them, keep rc 137."""
    proc, calls, out_dir = _run(tmp_path, rc=137, part=True)

    assert proc.returncode == 137, proc.stdout + proc.stderr
    assert len(_uploads(calls)) == 1, calls
    assert any("put-metric-data" in c and "ProductsWritten" in c for c in calls)
    assert any("put-metric-data" in c and "VisualizationFailed" in c for c in calls)
    # the truncated export artefact must be removed before upload
    assert not (out_dir / "false_color.tif.part").exists()
    assert (out_dir / "false_color.png").exists()


def test_metrics_publish_contactid_dimension_in_key_value_form(tmp_path):
    """put-metric-data takes `ContactId=<id>`; `Name=ContactId,Value=<id>` stores dims Name/Value."""
    _, calls, _ = _run(tmp_path, rc=137, part=True)
    for metric in ("ProductsWritten", "VisualizationFailed"):
        line = next(c for c in calls if "put-metric-data" in c and metric in c)
        assert "--dimensions ContactId=cid" in line, line
        assert "Name=" not in line and "Value=" not in line.replace("--value", ""), line


def test_renderer_failure_with_no_products_uploads_nothing(tmp_path):
    proc, calls, _ = _run(tmp_path, rc=137, write=False)

    assert proc.returncode == 137
    assert _uploads(calls) == []
    assert not any("ProductsWritten" in c for c in calls)
    assert any("VisualizationFailed" in c for c in calls)


def test_only_partial_artefact_is_not_salvaged(tmp_path):
    """A lone .tif.part is not a finished product: nothing is uploaded."""
    proc, calls, _ = _run(tmp_path, rc=1, write=False, part=True)

    assert proc.returncode == 1
    assert _uploads(calls) == []


def test_success_path_uploads_once_and_emits_products_written_only(tmp_path):
    proc, calls, _ = _run(tmp_path, rc=0)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(_uploads(calls)) == 1
    assert any("ProductsWritten" in c for c in calls)
    assert not any("VisualizationFailed" in c for c in calls)


# ---------------------------------------------------------------------------
# Honest render outcome (contact #10, job 321f3650): ProductsWritten counted
# every object under products/<date>/<contact>/ (6) although this run wrote 3,
# and a failed thermal product left the earlier run's thermal files "current".
# ---------------------------------------------------------------------------

_STALE_LISTING = """\
                           PRE superseded/
2026-12-13 14:48:00        100 viirs_nasa_thermal_cid.png
2026-12-13 14:48:00         10 viirs_nasa_thermal_cid.json
2026-12-13 14:48:00        900 viirs_nasa_thermal_cid.tif
2026-12-13 14:48:00        100 viirs_nasa_false_color_cid.png
2026-12-13 14:48:00         10 viirs_nasa_false_color_cid.json
"""
_TC_FILES = "viirs_nasa_false_color_cid.png viirs_nasa_false_color_cid.json"


def _metric_value(calls, name):
    line = next(c for c in calls if "put-metric-data" in c and name in c)
    return line.split("--value ")[1].split()[0]


def _ls_file(tmp_path: Path, text: str) -> str:
    p = tmp_path / "ls.txt"
    p.write_text(text, newline="\n")
    return p.as_posix()


def test_products_written_counts_only_files_of_this_run(tmp_path):
    """3 files written now, 6 objects under the prefix: the metric must say 3."""
    stale = "\n".join(f"2026-12-13 14:48:00 1 products/x/f{i}" for i in range(6)) + "\n"
    proc, calls, out_dir = _run(
        tmp_path, rc=0,
        extra_env={
            "STUB_LS_FILE": _ls_file(tmp_path, stale),
            "STUB_FILES": _TC_FILES + " viirs_nasa_false_color_cid.tif",
        },
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _metric_value(calls, "ProductsWritten") == "3"


def test_failed_product_fails_job_after_uploading_the_successful_ones(tmp_path):
    proc, calls, out_dir = _run(
        tmp_path, rc=1,
        extra_env={
            "STUB_FILES": _TC_FILES + " viirs_nasa_thermal_cid.png",  # partial thermal
            "STUB_FAILED": "thermal",
            "STUB_LS_FILE": _ls_file(tmp_path, _STALE_LISTING),
        },
    )

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert len(_uploads(calls)) == 1, calls
    assert any("VisualizationFailed" in c for c in calls)
    assert _metric_value(calls, "ProductsWritten") == "2"  # only the false colour pair
    # the failed product's partial output is not published
    assert not (out_dir / "viirs_nasa_thermal_cid.png").exists()
    assert (out_dir / "viirs_nasa_false_color_cid.png").exists()
    assert "product FAILED in this run: thermal" in proc.stdout


def test_stale_files_of_the_failed_product_are_moved_not_deleted_blindly(tmp_path):
    proc, calls, _ = _run(
        tmp_path, rc=1,
        extra_env={
            "STUB_FILES": _TC_FILES,
            "STUB_FAILED": "thermal",
            "STUB_LS_FILE": _ls_file(tmp_path, _STALE_LISTING),
        },
    )

    cps = [c for c in calls if c.startswith("aws s3 cp ")]
    rms = [c for c in calls if c.startswith("aws s3 rm ")]
    base = "s3://bkt/products/2026/12/13/cid/"
    for name in ("viirs_nasa_thermal_cid.png", "viirs_nasa_thermal_cid.json",
                 "viirs_nasa_thermal_cid.tif"):
        assert any(f"{base}{name} {base}superseded/" in c and c.endswith(("--sse-kms-key-id key",))
                   for c in cps), (name, cps)
        assert f"aws s3 rm {base}{name}" in rms, (name, rms)
    # the false colour product is NOT touched, nor is the superseded/ folder itself
    assert len(cps) == 3 and len(rms) == 3, (cps, rms)
    # copy first, remove second, both before the new upload
    idx = {c: i for i, c in enumerate(calls)}
    assert idx[cps[0]] < idx[rms[0]] < idx[_uploads(calls)[0]]
    assert "superseded stale thermal product" in proc.stdout


def test_renderer_killed_before_reporting_supersedes_product_with_no_png(tmp_path):
    """OOM kill (rc 137): no failed list was written; thermal has no PNG now."""
    proc, calls, _ = _run(
        tmp_path, rc=137,
        extra_env={
            "STUB_FILES": _TC_FILES,
            "STUB_LS_FILE": _ls_file(tmp_path, _STALE_LISTING),
        },
    )

    assert proc.returncode == 137
    cps = [c for c in calls if c.startswith("aws s3 cp ")]
    assert len(cps) == 3 and all("viirs_nasa_thermal_" in c for c in cps), cps


def test_clean_run_touches_no_earlier_products(tmp_path):
    proc, calls, _ = _run(
        tmp_path, rc=0,
        extra_env={
            "STUB_FILES": _TC_FILES + " viirs_nasa_thermal_cid.png",
            "STUB_FAILED": "",
            "STUB_LS_FILE": _ls_file(tmp_path, _STALE_LISTING),
        },
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not any(c.startswith(("aws s3 cp ", "aws s3 rm ")) for c in calls)


# ---------------------------------------------------------------------------
# true_color product (M5/M4/M3): downloaded and handled like the other products
# ---------------------------------------------------------------------------

def test_nasa_branch_downloads_m3_m4_m5_for_true_colour(tmp_path):
    proc, calls, _ = _run(tmp_path, rc=0)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    sync = next(c for c in calls if c.startswith("aws s3 sync") and "/sdr/" in c)
    for pattern in ("SVM03*.h5", "SVM04*.h5", "SVM05*.h5", "GMTCO*.h5"):
        assert pattern in sync, (pattern, sync)


def test_failed_true_color_supersedes_only_its_own_stale_files(tmp_path):
    stale = _STALE_LISTING + (
        "2026-12-13 14:48:00        100 viirs_nasa_true_color_cid.png\n"
        "2026-12-13 14:48:00         10 viirs_nasa_true_color_cid.json\n"
    )
    proc, calls, out_dir = _run(
        tmp_path, rc=1,
        extra_env={
            "STUB_FILES": _TC_FILES + " viirs_nasa_true_color_cid.png",  # partial
            "STUB_FAILED": "true_color",
            "STUB_LS_FILE": _ls_file(tmp_path, stale),
        },
    )

    assert proc.returncode == 1, proc.stdout + proc.stderr
    cps = [c for c in calls if c.startswith("aws s3 cp ")]
    assert len(cps) == 2 and all("viirs_nasa_true_color_" in c for c in cps), cps
    assert not (out_dir / "viirs_nasa_true_color_cid.png").exists()
    assert (out_dir / "viirs_nasa_false_color_cid.png").exists()


def test_renderer_killed_treats_a_missing_true_color_png_as_failed(tmp_path):
    stale = _STALE_LISTING + "2026-12-13 14:48:00 100 viirs_nasa_true_color_cid.png\n"
    proc, calls, _ = _run(
        tmp_path, rc=137,
        extra_env={"STUB_FILES": _TC_FILES, "STUB_LS_FILE": _ls_file(tmp_path, stale)},
    )

    assert proc.returncode == 137
    cps = [c for c in calls if c.startswith("aws s3 cp ")]
    assert any("viirs_nasa_true_color_cid.png" in c for c in cps), cps
