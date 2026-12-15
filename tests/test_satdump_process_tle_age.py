"""satdump_process.sh warns when the TLE it ends up using is stale.

Contact #10: the bundled scripts/tle/noaa20.tle was 103 days old and ~200 km off.
The script runs for real under bash with `curl` (always failing, so the bundled
fallback is used) and `satdump` stubbed. On Windows bash is WSL.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "satdump_process.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")

STUB_CURL = "#!/bin/bash\nexit 22\n"
STUB_SATDUMP = (
    "#!/bin/bash\n"
    'echo frame > "$4/out.cadu"\n'
    'echo "{}" > "$4/dataset.json"\n'
)


def _u(path: Path) -> str:
    p = str(path)
    if sys.platform != "win32":
        return p
    drive, rest = p.replace("\\", "/").split(":", 1)
    return f"/mnt/{drive.lower()}{rest}"


def _write(path: Path, text: str, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").encode())
    if executable:
        path.chmod(0o755)


def _epoch_today() -> str:
    now = datetime.now(timezone.utc)
    return f"{now:%y}{now.timetuple().tm_yday:03d}.50000000"


def _run(tmp_path: Path, epoch: str, extra_env: "dict[str, str] | None" = None) -> str:
    """Run the real script with a bundled TLE of the given epoch; return stdout."""
    _write(tmp_path / "scripts" / "satdump_process.sh", SCRIPT.read_text(), True)
    tle1 = f"1 43013U 17073A   {epoch}  .00000023  00000+0  31731-4 0  9994"
    tle2 = "2 43013  98.7798 183.6911 0001866  65.3086 294.8284 14.19523846455351"
    _write(tmp_path / "scripts" / "tle" / "noaa20.tle", f"NOAA 20\n{tle1}\n{tle2}\n")
    _write(tmp_path / "bin" / "curl", STUB_CURL, True)
    _write(tmp_path / "bin" / "satdump", STUB_SATDUMP, True)
    (tmp_path / "in.cs8").write_bytes(b"iq")
    out = tmp_path / "out"
    env = {"PATH": f"{_u(tmp_path / 'bin')}:/usr/local/bin:/usr/bin:/bin", **(extra_env or {})}
    args = [_u(tmp_path / "scripts" / "satdump_process.sh"), _u(tmp_path / "in.cs8"), _u(out)]
    if sys.platform == "win32":
        exports = " ".join(f"export {k}='{v}';" for k, v in env.items())
        proc = subprocess.run([BASH, "-c", f"{exports} bash {' '.join(args)}"],
                              capture_output=True, text=True)
    else:
        proc = subprocess.run([BASH, *args], capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "using bundled" in proc.stdout
    return proc.stdout


def test_warns_when_bundled_tle_is_stale(tmp_path):
    out = _run(tmp_path, "26244.90163555")  # 2026-09-01
    assert "[WARNING] TLE epoch 26244.90163555 is " in out
    assert "days old" in out


def test_no_warning_for_fresh_tle(tmp_path):
    out = _run(tmp_path, _epoch_today())
    assert "[WARNING]" not in out


def test_threshold_is_configurable(tmp_path):
    out = _run(tmp_path, _epoch_today(), {"TLE_MAX_AGE_DAYS": "-1"})
    assert "days old (> -1)" in out
