"""Behaviour tests for scripts/sync_receiver_health.sh (checks C1..C7).

The real script runs under bash with stubbed `systemctl`, `ss`, `ip` and `curl`
first on PATH (python3 is the real one). Every state the script reads comes from
fixture files in a per-test sandbox; the script's path overrides
(SYNC_STATUS_FILE etc.) point there. On Windows the bash is WSL, so sandbox
paths are translated to /mnt/<drive>/....
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sync_receiver_health.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")

CONTACT = "dryrun-0001"
DF_IP = "172.31.23.74"
WAN, LAN = 55888, 50000

STUB_SYSTEMCTL = r"""#!/bin/bash
# systemctl is-active <unit>: state from fixtures/systemctl.<unit> (default inactive)
unit="$2"
f="$STUB_ROOT/fx/systemctl.$unit"
state=inactive
[ -f "$f" ] && state=$(cat "$f")
echo "$state"
[ "$state" = "active" ]
"""

STUB_SS = r"""#!/bin/bash
cat "$STUB_ROOT/fx/ss.txt"
"""

STUB_IP = r"""#!/bin/bash
args="$*"
case "$args" in
    *"route show default"*) cat "$STUB_ROOT/fx/ip_default.txt" ;;
    *"addr show dev"*)      cat "$STUB_ROOT/fx/ip_addr.txt" ;;
    *"route get"*)          cat "$STUB_ROOT/fx/ip_get.txt" ;;
esac
exit 0
"""

STUB_CURL = r"""#!/bin/bash
args="$*"
case "$args" in
    *api/token*)              echo TOKEN ;;
    *meta-data/ami-id*)       echo ami-0da9217abb117f5a1 ;;
    *meta-data/instance-type*) echo c6i.xlarge ;;
    *)
        [ -f "$STUB_ROOT/fx/rest_unreachable" ] && exit 7
        cat "$STUB_ROOT/fx/rest.json"
        ;;
esac
"""

REAL_REST = Path(__file__).resolve().parent / "fixtures" / "ddx_rest_streamconfigs.json"


def _rest(device="eth1", wan=WAN, lan=LAN, direction="WanToLan", lan_device="lo",
          socket_type="udpClient", two_streams=False):
    """The REAL DDX REST body (captured fixture) with the given fields mutated."""
    body = json.loads(REAL_REST.read_text())
    arr = body["streamConfigs"]["array"]
    st = arr[0]["structure"]
    st["streamDirection"]["value"] = direction
    w = st["wanConfigs"]["array"][0]["structure"]
    w["device"]["value"], w["port"]["value"] = device, wan
    ln = st["lanConfigs"]["array"][0]["structure"]
    ln["device"]["value"], ln["port"]["value"], ln["socketType"]["value"] = lan_device, lan, socket_type
    if two_streams:
        arr.append(json.loads(REAL_REST.read_text())["streamConfigs"]["array"][0])
    return body


GOOD_REST = _rest()

GOOD_SS = (
    f"UNCONN 0 0 {DF_IP}:{WAN} 0.0.0.0:*\n"
    f"UNCONN 0 0 127.0.0.1:{LAN} 0.0.0.0:*\n"
)
GOOD_ROUTE_DEFAULT = "default via 172.31.16.1 dev eth0 proto dhcp src 172.31.16.10 metric 512\n"
GOOD_ADDR = f"3: eth1    inet {DF_IP}/20 brd 172.31.31.255 scope global eth1\n"
GOOD_ROUTE_GET = f"172.31.16.1 from {DF_IP} dev eth1 table 10001 uid 0\n    cache\n"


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


class Sandbox:
    def __init__(self, root: Path):
        self.root = root
        self.fx = root / "fx"
        self.state = root / "state"
        self.scripts = root / "scripts"
        self.run_dir = root / "run"
        for name, body in (("systemctl", STUB_SYSTEMCTL), ("ss", STUB_SS),
                           ("ip", STUB_IP), ("curl", STUB_CURL)):
            _write(root / "bin" / name, body, True)
        self.set_good()

    def fixture(self, name: str, text: str) -> None:
        _write(self.fx / name, text)

    def status(self, **overrides) -> None:
        st = {"bound": True, "bind": f"127.0.0.1:{LAN}", "heartbeat": time.time(),
              "contact_id": CONTACT, "contact_source": "tag"}
        st.update(overrides)
        _write(self.run_dir / "status.json", json.dumps(st))

    def set_good(self) -> None:
        self.fixture("systemctl.rtlogic-ddx", "active")
        self.fixture("systemctl.sync-receiver-listener", "active")
        self.fixture("rest.json", json.dumps(GOOD_REST))
        self.fixture("ss.txt", GOOD_SS)
        self.fixture("ip_default.txt", GOOD_ROUTE_DEFAULT)
        self.fixture("ip_addr.txt", GOOD_ADDR)
        self.fixture("ip_get.txt", GOOD_ROUTE_GET)
        self.status()
        _write(self.state / "provisioned", "ami-0da9217abb117f5a1\n")
        _write(self.scripts / "sync_receiver_listen.py", "print('listener')\n")
        _write(self.root / "uptime", "123.45 400.00\n")

    def run(self):
        env = {
            "PATH": f"{_u(self.root / 'bin')}:/usr/local/bin:/usr/bin:/bin",
            "STUB_ROOT": _u(self.root),
            "SYNC_STATUS_FILE": _u(self.run_dir / "status.json"),
            "SYNC_STATE_DIR": _u(self.state),
            "SYNC_SCRIPTS_DIR": _u(self.scripts),
            "SYNC_UPTIME_FILE": _u(self.root / "uptime"),
        }
        args = [CONTACT, DF_IP, str(WAN), str(LAN)]
        if sys.platform == "win32":
            exports = " ".join(f"export {k}='{v}';" for k, v in env.items())
            cmd = [BASH, "-c", f"{exports} bash {_u(SCRIPT)} {' '.join(args)}"]
            proc = subprocess.run(cmd, capture_output=True, text=True)
        else:
            proc = subprocess.run([BASH, str(SCRIPT), *args], capture_output=True,
                                  text=True, env=env)
        try:
            out = json.loads(proc.stdout)
        except ValueError:
            pytest.fail(f"stdout is not one JSON object: {proc.stdout!r} / {proc.stderr!r}")
        return proc, out


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


def test_all_checks_pass(sb):
    proc, out = sb.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out["ok"] is True and out["failed"] == []
    assert sorted(out["checks"]) == ["C1", "C2", "C3", "C4", "C5", "C6", "C7"]
    assert all(c["ok"] for c in out["checks"].values())
    assert out["contact_id"] == CONTACT
    assert out["ami_id"] == "ami-0da9217abb117f5a1"
    assert out["instance_type"] == "c6i.xlarge"
    assert out["uptime_seconds"] == pytest.approx(123.45)
    # sha256 of the (one) file in the scripts dir
    import hashlib
    assert out["scripts_sha256"] == {
        "sync_receiver_listen.py": hashlib.sha256(b"print('listener')\n").hexdigest()
    }
    assert proc.stdout.strip().count("\n") == 0, "exactly one JSON line"


def _assert_only(out, proc, check):
    assert proc.returncode == 1
    assert out["ok"] is False
    assert out["failed"] == [check], out["checks"]
    assert out["checks"][check]["ok"] is False
    assert out["checks"][check]["detail"]


def test_c1_ddx_inactive(sb):
    sb.fixture("systemctl.rtlogic-ddx", "failed")
    proc, out = sb.run()
    _assert_only(out, proc, "C1")
    assert "failed" in out["checks"]["C1"]["detail"]


def test_c2_passes_on_the_real_rest_fixture(sb):
    sb.fixture("rest.json", REAL_REST.read_text())
    proc, out = sb.run()
    assert proc.returncode == 0, out
    assert out["checks"]["C2"]["ok"] is True


@pytest.mark.parametrize("kw", [
    {"device": "eth0"}, {"wan": 1234}, {"lan_device": "eth0"}, {"lan": 9},
    {"direction": "LanToWan"}, {"socket_type": "udpServer"},
], ids=["wan-device", "wan-port", "lan-device", "lan-port", "lan-to-wan", "socket-type"])
def test_c2_stream_mismatch(sb, kw):
    sb.fixture("rest.json", json.dumps(_rest(**kw)))
    proc, out = sb.run()
    _assert_only(out, proc, "C2")


def test_c2_rejects_flat_shape(sb):
    flat = {"streamConfigs": [{"wanConfigDevice": "eth1", "wanConfigPort": WAN,
                               "lanConfigDevice": "lo", "lanConfigPort": LAN}]}
    sb.fixture("rest.json", json.dumps(flat))
    proc, out = sb.run()
    _assert_only(out, proc, "C2")


def test_c2_no_streams_and_rest_down(sb):
    sb.fixture("rest.json", json.dumps({"streamConfigs": {"array": []}}))
    proc, out = sb.run()
    _assert_only(out, proc, "C2")
    sb.fixture("rest.json", json.dumps(GOOD_REST))
    sb.fixture("rest_unreachable", "1")
    proc, out = sb.run()
    _assert_only(out, proc, "C2")
    assert "unreachable" in out["checks"]["C2"]["detail"]


def test_c2_accepts_string_ports(sb):
    sb.fixture("rest.json", json.dumps(_rest(wan=str(WAN), lan=str(LAN))))
    proc, out = sb.run()
    assert proc.returncode == 0, out


def test_c3_wan_not_bound(sb):
    sb.fixture("ss.txt", f"UNCONN 0 0 127.0.0.1:{LAN} 0.0.0.0:*\n")
    proc, out = sb.run()
    _assert_only(out, proc, "C3")


def test_c3_wan_bound_on_wildcard_is_not_enough(sb):
    # DDX must be bound to the dataflow IP; a wildcard bind on the port is not C3.
    sb.fixture("ss.txt", f"UNCONN 0 0 0.0.0.0:{WAN} 0.0.0.0:*\nUNCONN 0 0 127.0.0.1:{LAN} 0.0.0.0:*\n")
    proc, out = sb.run()
    _assert_only(out, proc, "C3")


def test_c4_listener_unit_inactive(sb):
    sb.fixture("systemctl.sync-receiver-listener", "activating")
    proc, out = sb.run()
    # C5 reads the status file, which is still good: only C4 fails.
    _assert_only(out, proc, "C4")


def test_c4_heartbeat_stale(sb):
    sb.status(heartbeat=time.time() - 120)
    proc, out = sb.run()
    _assert_only(out, proc, "C4")
    assert "heartbeat" in out["checks"]["C4"]["detail"]


def test_c4_not_bound_in_status(sb):
    sb.status(bound=False)
    proc, out = sb.run()
    _assert_only(out, proc, "C4")


def test_c4_loopback_not_in_ss(sb):
    sb.fixture("ss.txt", f"UNCONN 0 0 {DF_IP}:{WAN} 0.0.0.0:*\n")
    proc, out = sb.run()
    _assert_only(out, proc, "C4")


def test_c5_wrong_contact_id(sb):
    sb.status(contact_id="unassigned", contact_source="none")
    proc, out = sb.run()
    _assert_only(out, proc, "C5")


def test_c6_default_route_on_eth1(sb):
    sb.fixture("ip_default.txt", "default via 172.31.16.1 dev eth1 proto dhcp metric 100\n")
    proc, out = sb.run()
    _assert_only(out, proc, "C6")
    assert "default route" in out["checks"]["C6"]["detail"]


def test_c6_default_route_on_both(sb):
    sb.fixture("ip_default.txt", GOOD_ROUTE_DEFAULT + "default via 172.31.16.1 dev eth1 metric 600\n")
    proc, out = sb.run()
    _assert_only(out, proc, "C6")


def test_c6_source_route_lookup_wrong_nic(sb):
    # Default route is right (eth0 only) but the source-routed lookup leaves via eth0.
    sb.fixture("ip_get.txt", f"172.31.16.1 from {DF_IP} dev eth0 uid 0\n    cache\n")
    proc, out = sb.run()
    _assert_only(out, proc, "C6")
    assert "source lookup" in out["checks"]["C6"]["detail"]
    assert "default route" not in out["checks"]["C6"]["detail"]


def test_c7_provisioning_failed(sb):
    _write(sb.state / "provisioning.failed", "step=network_pin\n")
    proc, out = sb.run()
    _assert_only(out, proc, "C7")
    assert "network_pin" in out["checks"]["C7"]["detail"]


def test_c7_not_provisioned(sb):
    (sb.state / "provisioned").unlink()
    proc, out = sb.run()
    _assert_only(out, proc, "C7")


def test_failures_are_independent_and_all_reported(sb):
    sb.fixture("systemctl.rtlogic-ddx", "inactive")
    sb.fixture("ss.txt", "")
    sb.status(contact_id="other")
    proc, out = sb.run()
    assert proc.returncode == 1
    # C4 also fails because 127.0.0.1:LAN is absent from ss
    assert out["failed"] == ["C1", "C3", "C4", "C5"]


def test_script_is_lf_only_and_read_only():
    data = SCRIPT.read_bytes()
    assert b"\r" not in data
    text = data.decode()
    for forbidden in ("systemctl start", "systemctl restart", "systemctl stop", "rm -", " > /etc"):
        assert forbidden not in text
