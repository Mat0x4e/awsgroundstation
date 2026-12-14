"""render_entrypoint.sh: finished products must survive a later renderer failure.

Observed live (contact #10, 2026-12-13): visualize_nasa.py was SIGKILLed (rc 137,
OOM) in the GeoTIFF step AFTER the True Color PNG was written. The entrypoint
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
if [ "$1 $2" = "s3 ls" ]; then echo a; echo b; fi
exit 0
"""

_PY_STUB = """#!/bin/bash
echo "python3 $*" >> "$STUB_LOG"
mkdir -p "$RENDER_OUT_DIR"
if [ "${STUB_WRITE:-1}" = "1" ]; then
  : > "$RENDER_OUT_DIR/true_color.png"
  : > "$RENDER_OUT_DIR/true_color.json"
fi
if [ "${STUB_PART:-0}" = "1" ]; then : > "$RENDER_OUT_DIR/true_color.tif.part"; fi
exit "${STUB_RC:-0}"
"""


def _run(tmp_path: Path, *, rc: int, write: bool = True, part: bool = False):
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
    assert not (out_dir / "true_color.tif.part").exists()
    assert (out_dir / "true_color.png").exists()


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
