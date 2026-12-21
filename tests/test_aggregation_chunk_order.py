"""The CADU concatenation must follow numeric chunk order (chunk_2 before chunk_10).

Async SatDump chunks are in unpadded chunk_N/ directories. A plain `sort` joins
them as 0, 1, 10..19, 2, ..., so RT-STPS sees time jumps and writes duplicate
partial RDR granules. The real concatenation line is extracted from each script
and run under bash, so reverting the script to plain `sort` fails these tests.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")

N_CHUNKS = 13  # chunk_0..chunk_12 (crosses the 9 -> 10 boundary)


def _u(path: Path) -> str:
    p = str(path)
    if sys.platform != "win32":
        return p
    drive, rest = p.replace("\\", "/").split(":", 1)
    return f"/mnt/{drive.lower()}{rest}"


def _concat_line(script: str) -> str:
    lines = [
        ln.strip()
        for ln in (SCRIPTS / script).read_text().splitlines()
        if "xargs cat" in ln and "combined.cadu" in ln and not ln.lstrip().startswith("#")
    ]
    assert len(lines) == 1, f"expected exactly one concatenation line in {script}: {lines}"
    return lines[0]


@pytest.mark.parametrize("script", ["aggregation_entrypoint.sh", "aggregation.sh"])
def test_chunks_concatenated_in_numeric_order(tmp_path, script):
    work = tmp_path / "work"
    for n in range(N_CHUNKS):
        d = work / "cadu" / f"chunk_{n}"
        d.mkdir(parents=True)
        (d / "npp_hrd.cadu").write_bytes(bytes([65 + n]))  # 'A' + chunk index

    line = _concat_line(script)
    assert "cadu" in line and re.search(r"\bsort\b", line)
    # harness file: avoids the Windows bash launcher expanding $VARS on the command line
    harness = tmp_path / "harness.sh"
    harness.write_bytes(f"set -e\nWORK_DIR='{_u(work)}'\n{line}\n".encode())
    proc = subprocess.run([BASH, _u(harness)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr

    expected = bytes(65 + n for n in range(N_CHUNKS))
    assert (work / "combined.cadu").read_bytes() == expected
