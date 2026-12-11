"""Contract tests for scripts/sync_receiver_finish.sh.

Runs the real script under bash with stubs (`aws`, `systemctl`, `curl`,
`journalctl`, `ip`, `ss`) first on PATH. The script's path overrides
(SYNC_SPOOL_DIR etc.) point into a per-test sandbox. The `aws` stub records
every call and copies each uploaded source file into `uploads/` so tests can
inspect what was sent (for example the evidence tarball). On Windows the bash
is WSL, so sandbox paths are translated to /mnt/<drive>/....
"""
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sync_receiver_finish.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")

CONTACT = "c1"

STUB_AWS = r"""#!/bin/bash
echo "aws $*" >> "$STUB_ROOT/aws.log"
if [ "$1" = "s3" ] && [ "$2" = "cp" ]; then
    src="$3"; dst="$4"
    case "$dst" in
        */cadu/combined.cadu)
            if [ -e "$(dirname "$src")/.uploaded" ]; then echo ".uploaded present at cadu upload" >> "$STUB_ROOT/events.log"; fi
            echo "cadu_src=$src" >> "$STUB_ROOT/events.log"
            [ "${FAIL_CADU:-0}" = "1" ] && exit 1 ;;
        */raw/raw_capture.bin) [ "${FAIL_RAW:-0}" = "1" ] && exit 1 ;;
        */evidence/evidence.tar.gz) [ "${FAIL_EVIDENCE:-0}" = "1" ] && exit 1 ;;
    esac
    if [ -f "$src" ]; then
        mkdir -p "$STUB_ROOT/uploads"
        cp "$src" "$STUB_ROOT/uploads/$(echo "$dst" | tr '/:' '__')"
    fi
fi
exit 0
"""

STUB_SYSTEMCTL = r"""#!/bin/bash
echo "systemctl $*" >> "$STUB_ROOT/systemctl.log"
case "${ROTATE:-ok}" in
    ok)      echo '{"segment":"c1","closed_at":"2026-11-22T10:00:00Z","packets":3,"bytes":30}' > "$SYNC_RUN_DIR/last_rotation.json" ;;
    delayed) ( sleep 1; echo '{"segment":"c1","packets":3,"bytes":30}' > "$SYNC_RUN_DIR/last_rotation.json" ) & ;;
    hang)    ;;
    fail)    exit 5 ;;
esac
exit 0
"""

STUB_CURL = r"""#!/bin/bash
echo "curl $*" >> "$STUB_ROOT/curl.log"
case "$*" in
    *api/token*)               echo TOKEN ;;
    *meta-data/ami-id*)        echo ami-0da9217abb117f5a1 ;;
    *meta-data/instance-type*) echo c6i.xlarge ;;
    *)                         echo '{"streamConfigs":[]}' ;;
esac
"""

STUB_JOURNALCTL = r"""#!/bin/bash
echo "journalctl $*" >> "$STUB_ROOT/journalctl.log"
for a in "$@"; do
    if [ "$a" = "boot" ]; then echo "Failed to parse timestamp: boot"; exit 1; fi
done
echo "journal-lines-of-$*"
"""
STUB_PLAIN = r"""#!/bin/bash
echo "stub-output-of-$(basename "$0")"
"""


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


def _segment(root: Path, name: str, raw: "str | None" = None, cadu: "str | None" = None) -> Path:
    seg = root / "spool" / name
    seg.mkdir(parents=True)
    if raw is not None:
        (seg / "raw_capture.bin").write_bytes(raw.encode())
    if cadu is not None:
        (seg / "combined.cadu").write_bytes(cadu.encode())
    _write(seg / "segment.json", json.dumps({"segment": name}))
    return seg


def _run(root: Path, *, outcome: "str | None" = None, rotate: str = "ok",
         fail_raw: bool = False, fail_cadu: bool = False, fail_evidence: bool = False,
         wait: int = 1, contact: str = CONTACT):
    """Run the script once. Returns (proc, aws_log, events_log)."""
    (root / "run").mkdir(exist_ok=True)
    (root / "etc").mkdir(exist_ok=True)
    (root / "spool").mkdir(exist_ok=True)
    _write(root / "bin" / "aws", STUB_AWS, True)
    _write(root / "bin" / "systemctl", STUB_SYSTEMCTL, True)
    _write(root / "bin" / "curl", STUB_CURL, True)
    _write(root / "bin" / "journalctl", STUB_JOURNALCTL, True)
    for name in ("ip", "ss"):
        _write(root / "bin" / name, STUB_PLAIN, True)
    env = {
        "PATH": f"{_u(root / 'bin')}:/usr/local/bin:/usr/bin:/bin",
        "STUB_ROOT": _u(root),
        "SYNC_SPOOL_DIR": _u(root / "spool"),
        "SYNC_RUN_DIR": _u(root / "run"),
        "SYNC_STATE_DIR": _u(root / "state"),
        "SYNC_SCRIPTS_DIR": _u(root / "scripts"),
        "FINISH_LOG_FILE": _u(root / "finish.log"),
        "EVIDENCE_TMP": _u(root / "tmp"),
        "ROTATE_WAIT_SECONDS": str(wait),
        "ROTATE": rotate,
        "FAIL_RAW": "1" if fail_raw else "0",
        "FAIL_CADU": "1" if fail_cadu else "0",
        "FAIL_EVIDENCE": "1" if fail_evidence else "0",
    }
    (root / "tmp").mkdir(exist_ok=True)
    (root / "scripts").mkdir(exist_ok=True)
    args = ["bkt", contact, "2026/11/22"] + ([outcome] if outcome is not None else [])
    if sys.platform == "win32":
        exports = " ".join(f"export {k}='{v}';" for k, v in env.items())
        proc = subprocess.run(
            [BASH, "-c", f"{exports} bash {_u(SCRIPT)} {' '.join(args)}"],
            capture_output=True, text=True,
        )
    else:
        proc = subprocess.run([BASH, str(SCRIPT), *args], capture_output=True,
                              text=True, env=env)

    def _read(name):
        p = root / name
        return p.read_text() if p.exists() else ""

    return proc, _read("aws.log"), _read("events.log")


def _evidence_members(root: Path):
    files = list((root / "uploads").glob("*evidence_evidence.tar.gz"))
    assert len(files) == 1, f"evidence bundle not uploaded: {list((root / 'uploads').glob('*'))}"
    with tarfile.open(files[0]) as tf:
        names = tf.getnames()
        ctx = None
        for m in tf.getmembers():
            if m.name.endswith("finish_context.json"):
                ctx = json.loads(tf.extractfile(m).read())
    return names, ctx


# --- original three contracts, adapted to the spool layout --------------------

def test_failing_raw_upload_does_not_block_cadu_upload(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, log, _ = _run(tmp_path, fail_raw=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "/cadu/combined.cadu" in log, "parsed capture must still be uploaded"
    assert '"level":"WARN"' in proc.stdout and "Raw capture upload failed" in proc.stdout


def test_raw_uploaded_before_cadu_on_success(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, log, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert log.index("/raw/raw_capture.bin") < log.index("/cadu/combined.cadu")


def test_raw_preserved_when_parse_is_empty(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="")
    proc, log, _ = _run(tmp_path)
    assert proc.returncode != 0, "empty parsed capture must still fail the handoff"
    assert "/raw/raw_capture.bin" in log, "raw evidence uploaded even when parse is empty"
    assert "/cadu/combined.cadu" not in log


# --- task 3.1 ----------------------------------------------------------------

def test_upload_order_is_evidence_raw_cadu(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, log, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    i_ev = log.index("/evidence/evidence.tar.gz")
    i_raw = log.index("/raw/raw_capture.bin")
    i_cadu = log.index("/cadu/combined.cadu")
    assert i_ev < i_raw < i_cadu


def test_failing_evidence_upload_does_not_block_raw_or_cadu(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, log, _ = _run(tmp_path, fail_evidence=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "/raw/raw_capture.bin" in log and "/cadu/combined.cadu" in log
    assert "Evidence upload failed" in proc.stdout


def test_rotation_requested_with_sigusr1_and_waits_for_record(tmp_path):
    seg = _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, _, _ = _run(tmp_path, rotate="delayed", wait=10)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    sc = (tmp_path / "systemctl.log").read_text()
    assert "kill -s USR1 sync-receiver-listener" in sc
    assert "Listener rotated" in proc.stdout
    assert "No rotation record" not in proc.stdout
    assert (seg / ".uploaded").exists()


def test_stale_rotation_record_is_not_trusted(tmp_path):
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / "last_rotation.json").write_text('{"segment":"old"}')
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, _, _ = _run(tmp_path, rotate="hang", wait=1)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "No rotation record" in proc.stdout
    assert "Listener rotated" not in proc.stdout


def test_listener_not_running_proceeds_with_warning(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, log, _ = _run(tmp_path, rotate="fail")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Listener not running" in proc.stdout
    assert "/cadu/combined.cadu" in log


def test_unassigned_segment_is_adopted_and_recorded(tmp_path):
    _segment(tmp_path, "unassigned-20261122T090000Z", raw="old", cadu="old-frames")
    new = _segment(tmp_path, "unassigned-20261122T110000Z", raw="new", cadu="new-frames")
    proc, log, events = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert '"level":"WARN"' in proc.stdout and "adopting unassigned-20261122T110000Z" in proc.stdout
    assert "unassigned-20261122T110000Z/combined.cadu" in events, "newest segment uploaded"
    assert "unassigned-20261122T090000Z/combined.cadu" not in events
    assert (new / ".uploaded").exists()
    _, ctx = _evidence_members(tmp_path)
    assert ctx["adopted_from"] == "unassigned-20261122T110000Z"


def test_own_segment_preferred_over_unassigned(tmp_path):
    _segment(tmp_path, "unassigned-20261122T110000Z", raw="x", cadu="other")
    _segment(tmp_path, CONTACT, raw="r", cadu="mine")
    proc, _, events = _run(tmp_path)
    assert proc.returncode == 0
    assert f"/{CONTACT}/combined.cadu" in events
    _, ctx = _evidence_members(tmp_path)
    assert ctx["adopted_from"] == ""


def test_empty_capture_exit_code_by_outcome(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="")
    proc, log, _ = _run(tmp_path, outcome="completed")
    assert proc.returncode == 1
    assert "/evidence/evidence.tar.gz" in log, "evidence before the failure exit"
    root2 = tmp_path / "second"
    root2.mkdir()
    _segment(root2, CONTACT, raw="raw", cadu="")
    proc, log, _ = _run(root2, outcome="failed")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "/cadu/combined.cadu" not in log


def test_default_outcome_is_completed(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="")
    proc, _, _ = _run(tmp_path, outcome=None)
    assert proc.returncode == 1


def test_no_segment_at_all_completed_fails_failed_succeeds(tmp_path):
    proc, log, _ = _run(tmp_path, outcome="completed")
    assert proc.returncode == 1
    assert "/evidence/evidence.tar.gz" in log
    root2 = tmp_path / "second"
    root2.mkdir()
    proc, log, _ = _run(root2, outcome="failed")
    assert proc.returncode == 0
    assert "/evidence/evidence.tar.gz" in log


def test_uploaded_marker_written_only_after_successful_frame_upload(tmp_path):
    seg = _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, _, events = _run(tmp_path, fail_cadu=True)
    assert proc.returncode != 0
    assert not (seg / ".uploaded").exists(), "frame upload failed: segment must stay re-runnable"
    root2 = tmp_path / "second"
    root2.mkdir()
    seg2 = _segment(root2, CONTACT, raw="raw", cadu="frames")
    proc, _, events = _run(root2)
    assert proc.returncode == 0
    assert (seg2 / ".uploaded").exists()
    assert ".uploaded present at cadu upload" not in events, "marker must come after the upload"


def test_evidence_contents_and_no_credential_paths(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    (tmp_path / "run").mkdir(exist_ok=True)
    (tmp_path / "run" / "status.json").write_text('{"contact_id":"c1"}')
    proc, _, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    names, ctx = _evidence_members(tmp_path)
    joined = "\n".join(names)
    for expected in ("status.json", "segment.json", "journal-rtlogic-ddx.txt",
                     "journal-listener.txt", "ip-addr.txt", "ip-route.txt", "ip-rule.txt",
                     "ss-lunp.txt", "udp-counters.txt", "failed-units.txt",
                     "scripts-sha256.txt", "ddx-streams.json", "finish_context.json"):
        assert expected in joined, f"{expected} missing from {names}"
    assert ctx["ami_id"] == "ami-0da9217abb117f5a1"
    assert ctx["instance_type"] == "c6i.xlarge"
    assert ctx["outcome"] == "completed"
    low = joined.lower()
    assert "credential" not in low and "/iam" not in low and "security-credentials" not in low
    imds = [ln for ln in (tmp_path / "curl.log").read_text().splitlines() if "169.254.169.254" in ln]
    assert imds, "IMDS should be queried for ami-id / instance-type"
    for ln in imds:
        assert "/iam" not in ln and "security-credentials" not in ln
        assert any(k in ln for k in ("api/token", "meta-data/ami-id", "meta-data/instance-type")), ln


def test_log_uploaded_on_failure_exit(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="")
    proc, log, _ = _run(tmp_path)
    assert proc.returncode == 1
    assert "/logs/sync_receiver_finish.log" in log


def test_invalid_outcome_and_contact_rejected(tmp_path):
    proc, log, _ = _run(tmp_path, outcome="bogus")
    assert proc.returncode == 2
    assert "/cadu/" not in log and "/evidence/" not in log
    root2 = tmp_path / "second"
    root2.mkdir()
    proc, log, _ = _run(root2, contact="bad_id")
    assert proc.returncode == 2


def test_script_is_lf_only():
    assert b"\r" not in SCRIPT.read_bytes()


# --- task 3.2: evidence upload on a FAILED contact ----------------------------

def _failed_inputs(root: Path) -> Path:
    """Empty raw-less capture: a raw tee exists, the frame file is missing."""
    seg = _segment(root, CONTACT, raw="raw-bytes", cadu=None)
    assert not (seg / "combined.cadu").exists()
    return seg


def test_failed_outcome_uploads_evidence_and_raw_exits_zero_without_cadu(tmp_path):
    seg = _failed_inputs(tmp_path)
    proc, log, _ = _run(tmp_path, outcome="failed")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "/evidence/evidence.tar.gz" in log
    assert "/raw/raw_capture.bin" in log
    assert "/cadu/" not in log, "no frame upload attempted"
    assert not (seg / ".uploaded").exists()


def test_same_inputs_with_completed_exit_one_after_evidence(tmp_path):
    _failed_inputs(tmp_path)
    proc, log, _ = _run(tmp_path, outcome="completed")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "/evidence/evidence.tar.gz" in log, "P1: evidence uploaded before the failure exit"
    assert "/raw/raw_capture.bin" in log
    assert "/cadu/" not in log
# --- DR-1 fixes: F4 journals, U6 DDX statistics, F7 per-run log -----------------
def _member_text(root: Path, suffix: str) -> str:
    files = list((root / "uploads").glob("*evidence_evidence.tar.gz"))
    with tarfile.open(files[0]) as tf:
        for m in tf.getmembers():
            if m.name.endswith(suffix):
                return tf.extractfile(m).read().decode()
    raise AssertionError(f"{suffix} not in bundle")
def test_journals_use_current_boot_not_since_boot(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, _, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for name in ("journal-rtlogic-ddx.txt", "journal-listener.txt", "journal-install-scripts.txt"):
        text = _member_text(tmp_path, name)
        assert "Failed to parse timestamp" not in text, name
        assert "journal-lines-of--u" in text and " -b " in text, text
def test_ddx_statistics_in_evidence_and_failed_curl_tolerated(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, _, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    names, _ = _evidence_members(tmp_path)
    joined = "\n".join(names)
    for expected in ("ddx-streamStatuses.json", "ddx-overviewStatus.json", "ddx-healthStatus.json",
                     "ddx-compositeStatus.json", "ddx-projectVersion.json"):
        assert expected in joined, f"{expected} missing from {names}"
    curl = (tmp_path / "curl.log").read_text()
    assert "http://localhost:80/rest/dataDefender/_attribute/streamStatuses/" in curl
    assert "http://localhost:80/rest/systemMonitor/_attribute/projectVersion/" in curl
def test_failing_ddx_curl_does_not_fail_finish(tmp_path):
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    # _run rewrites the stubs, so patch the stub text for this run only
    global STUB_CURL
    saved = STUB_CURL
    STUB_CURL = "#!/bin/bash\nexit 7\n"
    try:
        proc, log, _ = _run(tmp_path)
    finally:
        STUB_CURL = saved
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "/cadu/combined.cadu" in log
def test_uploaded_finish_log_has_only_current_run(tmp_path):
    _write(tmp_path / "finish.log", "OLD-CONTACT-LINE-1\nOLD-CONTACT-LINE-2\n")
    _segment(tmp_path, CONTACT, raw="raw", cadu="frames")
    proc, _, _ = _run(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    up = list((tmp_path / "uploads").glob("*logs_sync_receiver_finish.log"))
    assert len(up) == 1
    text = up[0].read_text()
    assert "OLD-CONTACT-LINE" not in text
    assert "Finishing contact=c1" in text
    # the local history is kept
    assert "OLD-CONTACT-LINE-1" in (tmp_path / "finish.log").read_text()
