"""Behaviour tests for scripts/sync_receiver_provision.sh (task 5.1).

The real script runs under bash inside a sandbox root (PROVISION_ROOT) with
stubbed `ip`, `systemctl`, `networkctl`, `sysctl`, `curl` and a stub standing in
for the AMI's python helpers (configure_streams.py / save_default_config.py).
Every stub appends to one `calls.log`, so the tests assert the ORDER of the
steps. On Windows the bash is WSL, so sandbox paths are translated to /mnt/<drive>/....
"""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sync_receiver_provision.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")

BUCKET = "sync-bucket"
DF_IP = "172.31.23.74"
WAN, LAN = 55888, 50000

STUB_IP = r"""#!/bin/bash
echo "ip $*" >> "$STUB_ROOT/calls.log"
case "$*" in
    *"route show default"*)
        [ -f "$STUB_ROOT/fx/default_routes" ] && cat "$STUB_ROOT/fx/default_routes" ;;
    *"addr show dev"*)
        n=$(cat "$STUB_ROOT/fx/ip_polls" 2>/dev/null || echo 0)
        echo $((n + 1)) > "$STUB_ROOT/fx/ip_polls"
        if [ -f "$STUB_ROOT/fx/eth1_never" ]; then exit 0; fi
        if [ "$n" -ge "$(cat "$STUB_ROOT/fx/eth1_after" 2>/dev/null || echo 0)" ]; then
            echo "3: eth1    inet ${DF_IP}/20 brd 172.31.31.255 scope global eth1"
        fi ;;
esac
exit 0
"""
STUB_SIMPLE = r"""#!/bin/bash
echo "$(basename "$0") $*" >> "$STUB_ROOT/calls.log"
exit 0
"""
STUB_CURL = r"""#!/bin/bash
case "$*" in
    *api/token*)               echo TOKEN ;;
    *meta-data/ami-id*)        echo ami-0da9217abb117f5a1 ;;
    *meta-data/instance-type*) echo c6i.xlarge ;;
    *)
        echo "curl rest" >> "$STUB_ROOT/calls.log"
        [ -f "$STUB_ROOT/fx/rest_unreachable" ] && exit 7
        cat "$STUB_ROOT/fx/rest.json" ;;
esac
"""
# Stands in for `python3 <GS_BIN>/<helper>.py ...` (DDX_PYTHON).
STUB_DDX_PYTHON = r"""#!/bin/bash
helper="$(basename "$1")"
case "$helper" in
    configure_streams.py)
        echo "configure $*" >> "$STUB_ROOT/calls.log"
        cp "$3" "$STUB_ROOT/fx/stream_json_at_configure.json"
        n=$(cat "$STUB_ROOT/fx/configure_calls" 2>/dev/null || echo 0)
        echo $((n + 1)) > "$STUB_ROOT/fx/configure_calls"
        if [ "$n" -lt "$(cat "$STUB_ROOT/fx/configure_fail_first" 2>/dev/null || echo 0)" ]; then
            echo "HTTP 400" >&2; exit 1
        fi
        [ -f "$STUB_ROOT/fx/configure_noop" ] || cp "$STUB_ROOT/fx/rest_applied.json" "$STUB_ROOT/fx/rest.json"
        exit 0 ;;
    save_default_config.py)
        echo "save $*" >> "$STUB_ROOT/calls.log"
        n=$(cat "$STUB_ROOT/fx/save_calls" 2>/dev/null || echo 0)
        echo $((n + 1)) > "$STUB_ROOT/fx/save_calls"
        exit 0 ;;
esac
exit 99
"""


REAL_REST = Path(__file__).resolve().parent / "fixtures" / "ddx_rest_streamconfigs.json"


def _rest(device="eth1", wan=WAN, lan=LAN, extra_streams=(), direction="WanToLan",
          lan_device="lo", socket_type="udpClient"):
    """The REAL DDX REST body (captured fixture) with the given fields mutated."""
    body = json.loads(REAL_REST.read_text())
    arr = body["streamConfigs"]["array"]
    st = arr[0]["structure"]
    st["streamDirection"]["value"] = direction
    w = st["wanConfigs"]["array"][0]["structure"]
    w["device"]["value"], w["port"]["value"] = device, wan
    ln = st["lanConfigs"]["array"][0]["structure"]
    ln["device"]["value"], ln["port"]["value"], ln["socketType"]["value"] = lan_device, lan, socket_type
    arr.extend(extra_streams)
    return body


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


def _bash(cmd_args, env, cwd=None):
    if sys.platform == "win32":
        exports = " ".join(f"export {k}='{v}';" for k, v in env.items())
        line = " ".join(f"'{a}'" for a in cmd_args)
        return subprocess.run([BASH, "-c", f"{exports} bash {line}"],
                              capture_output=True, text=True, timeout=300)
    return subprocess.run([BASH, *cmd_args], capture_output=True, text=True,
                          env=env, timeout=300)


class Sandbox:
    def __init__(self, root: Path):
        self.root = root
        self.fx = root / "fx"
        self.pr = root / "root"  # PROVISION_ROOT
        for name, body in (("ip", STUB_IP), ("curl", STUB_CURL),
                           ("systemctl", STUB_SIMPLE), ("networkctl", STUB_SIMPLE),
                           ("sysctl", STUB_SIMPLE), ("ddx_python", STUB_DDX_PYTHON)):
            _write(root / "bin" / name, body, True)
        # The stream that ships in the AMI (wrong device) -> configure must run.
        self.fixture("rest.json", json.dumps(_rest(device="eth0")))
        self.fixture("rest_applied.json", json.dumps(_rest()))
        self.pr.mkdir()
        self.calls_path = root / "calls.log"

    def fixture(self, name, text):
        _write(self.fx / name, text)

    def env(self, **extra):
        env = {
            "PATH": f"{_u(self.root / 'bin')}:/usr/local/bin:/usr/bin:/bin",
            "STUB_ROOT": _u(self.root),
            "DF_IP": DF_IP,
            "PROVISION_ROOT": _u(self.pr),
            "DDX_PYTHON": _u(self.root / "bin" / "ddx_python"),
            "WAIT_ETH1_SECONDS": "2", "WAIT_REST_SECONDS": "2", "POLL_INTERVAL": "1",
            "CONFIGURE_INTERVAL": "0", "SAVE_DELAY": "0",
        }
        env.update({k: str(v) for k, v in extra.items()})
        return env

    def run(self, args=None, **extra):
        args = args or [BUCKET, DF_IP, str(WAN), str(LAN)]
        return _bash([_u(SCRIPT), *args], self.env(**extra))

    def calls(self):
        if not self.calls_path.exists():
            return []
        return self.calls_path.read_text().splitlines()

    def count(self, name):
        p = self.fx / name
        return int(p.read_text()) if p.exists() else 0

    def path(self, rel):
        return self.pr / rel

    def failed(self):
        p = self.path("var/lib/sync_receiver/provisioning.failed")
        return json.loads(p.read_text()) if p.exists() else None

    def marker(self):
        p = self.path("var/lib/sync_receiver/provisioned")
        return json.loads(p.read_text()) if p.exists() else None


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


def _index(calls, prefix, start=0):
    for i in range(start, len(calls)):
        if calls[i].startswith(prefix):
            return i
    pytest.fail(f"no call starting with {prefix!r} after index {start} in {calls}")


def test_happy_path_step_order(sb):
    p = sb.run()
    assert p.returncode == 0, p.stdout + p.stderr
    calls = sb.calls()
    i_eth = _index(calls, "ip -4 addr show dev eth1")
    i_pin = _index(calls, "networkctl reload", i_eth)
    i_sys = _index(calls, "sysctl -w net.core.rmem_max=33554432", i_pin)
    i_rest = _index(calls, "curl rest", i_sys)
    i_conf = _index(calls, "configure", i_rest)
    i_save = _index(calls, "save", i_conf)
    i_back = _index(calls, "curl rest", i_save)
    i_reload = _index(calls, "systemctl daemon-reload", i_back)
    i_inst = _index(calls, "systemctl start sync-receiver-install-scripts.service", i_reload)
    _index(calls, "systemctl enable --now sync-receiver-listener.service", i_inst)
    assert sb.failed() is None
    assert sb.marker() is not None


def test_stream_json_content_and_written_before_configure(sb):
    assert sb.run().returncode == 0
    expected = {"ddx_streams": [{
        "streamName": "Downlink", "maximumWanRate": 4000000000,
        "lanConfigDevice": "lo", "lanConfigPort": LAN,
        "wanConfigDevice": "eth1", "wanConfigPort": WAN, "isUplink": False}]}
    on_disk = json.loads(sb.path("opt/aws/groundstation/customer_stream_config.json").read_text())
    assert on_disk == expected
    # the file the helper was handed at configure time is that same content
    assert json.loads((sb.fx / "stream_json_at_configure.json").read_text()) == expected


def test_stream_values_come_from_the_arguments(sb):
    sb.fixture("rest_applied.json", json.dumps(_rest(device="eth2", wan=1234, lan=4321)))
    p = sb.run([BUCKET, DF_IP, "1234", "4321", "eth2", "1000000"])
    assert p.returncode == 0, p.stdout + p.stderr
    s = json.loads(sb.path("opt/aws/groundstation/customer_stream_config.json").read_text())["ddx_streams"][0]
    assert (s["wanConfigDevice"], s["wanConfigPort"], s["lanConfigPort"], s["maximumWanRate"]) == (
        "eth2", 1234, 4321, 1000000)
    assert "ip -4 addr show dev eth2" in "\n".join(sb.calls())


def test_network_pin_default_route_only_on_eth0_and_source_rule_kept(sb):
    assert sb.run().returncode == 0
    drop = sb.path("etc/systemd/network/70-eth1.network.d/zz-sync-receiver-no-default-route.conf").read_text()
    dhcp4 = drop.split("[DHCPv4]")[1].split("[")[0]
    assert "UseGateway=no" in dhcp4.splitlines()
    assert "RoutingPolicyRule" not in drop and "Table=" not in drop
    calls = "\n".join(sb.calls())
    assert "ip -4 route del default dev eth1" in calls
    assert "ip rule" not in calls and "ip -4 rule" not in calls
    assert not list(sb.path("etc/systemd/network").glob("*eth0*"))  # eth0 untouched


def test_network_pin_dropin_sorts_after_ec2_net_utils_files(sb):
    assert sb.run().returncode == 0
    names = [p.name for p in sb.path("etc/systemd/network/70-eth1.network.d").glob("*.conf")]
    assert len(names) == 1
    # networkd merges drop-ins sorted by file name; the later file wins.
    assert names[0] > "eni.conf" and names[0] > "ec2net_policy_4.conf"


def test_network_pin_uses_only_valid_gateway_keys(sb):
    assert sb.run().returncode == 0
    drop = sb.path("etc/systemd/network/70-eth1.network.d/zz-sync-receiver-no-default-route.conf").read_text()
    assert "[DHCPv6]" not in drop
    ra = drop.split("[IPv6AcceptRA]")[1].split("[")[0]
    assert "UseGateway=no" in ra.splitlines()


def test_network_pin_removes_the_old_dropin_name(sb):
    d = sb.path("etc/systemd/network/70-eth1.network.d")
    d.mkdir(parents=True)
    (d / "10-sync-receiver-no-default-route.conf").write_text("[DHCPv4]\nUseGateway=no\n")
    assert sb.run().returncode == 0
    assert not (d / "10-sync-receiver-no-default-route.conf").exists()


def test_network_pin_fails_if_default_route_remains_on_eth1(sb):
    sb.fixture("default_routes", "default via 172.31.16.1 dev eth0 proto dhcp metric 512\n"
                                 "default via 172.31.16.1 dev eth1 proto dhcp metric 513\n")
    p = sb.run()
    assert p.returncode == 1
    assert sb.failed()["step"] == "network_pin"


def test_network_pin_passes_when_only_eth0_has_default_route(sb):
    sb.fixture("default_routes", "default via 172.31.16.1 dev eth0 proto dhcp metric 512\n")
    assert sb.run().returncode == 0


def test_sysctl_rmem_max_persisted_and_applied(sb):
    assert sb.run().returncode == 0
    assert sb.path("etc/sysctl.d/90-sync-receiver.conf").read_text().strip() == "net.core.rmem_max = 33554432"
    assert "sysctl -w net.core.rmem_max=33554432" in sb.calls()


def test_configure_retries_until_success(sb):
    sb.fixture("configure_fail_first", "3")
    p = sb.run()
    assert p.returncode == 0, p.stdout + p.stderr
    assert sb.count("configure_calls") == 4  # 3 x HTTP 400, then success
    assert sb.count("save_calls") == 1
    assert sb.failed() is None


def test_configure_gives_up_after_six_attempts_and_records_the_step(sb):
    sb.fixture("configure_fail_first", "99")
    p = sb.run()
    assert p.returncode == 1
    assert sb.count("configure_calls") == 6
    assert sb.count("save_calls") == 0
    f = sb.failed()
    assert f is not None and f["step"] == "configure"
    assert sb.marker() is None
    assert not any(c.startswith("systemctl daemon-reload") for c in sb.calls())  # later steps never ran


def test_eth1_never_appearing_fails_the_first_step(sb):
    sb.fixture("eth1_never", "1")
    p = sb.run()
    assert p.returncode == 1
    assert sb.failed()["step"] == "wait_eth1"
    assert not any(c.startswith("networkctl") for c in sb.calls())  # nothing after the failed step
    assert sb.marker() is None


def test_eth1_appearing_late_is_waited_for(sb):
    sb.fixture("eth1_after", "1")
    p = sb.run(WAIT_ETH1_SECONDS="5")
    assert p.returncode == 0, p.stdout + p.stderr
    assert sb.count("ip_polls") >= 2


def test_rest_never_up_fails_the_wait_rest_step(sb):
    sb.fixture("rest_unreachable", "1")
    p = sb.run()
    assert p.returncode == 1
    assert sb.failed()["step"] == "wait_rest"
    assert sb.count("configure_calls") == 0


def test_readback_mismatch_fails_the_readback_step(sb):
    sb.fixture("configure_noop", "1")  # configure "succeeds" but DDX still shows the old stream
    p = sb.run()
    assert p.returncode == 1
    assert sb.failed()["step"] == "readback"
    assert sb.marker() is None


def test_readback_rejects_an_extra_stream(sb):
    extra = json.loads(REAL_REST.read_text())["streamConfigs"]["array"][0]
    sb.fixture("rest_applied.json", json.dumps(_rest(extra_streams=[extra])))
    p = sb.run()
    assert p.returncode == 1 and sb.failed()["step"] == "readback"


def test_real_rest_fixture_matches_defaults():
    # Guard: the captured fixture is what the script defaults expect.
    assert json.loads(REAL_REST.read_text()) == _rest()


@pytest.mark.parametrize("kw", [
    {"device": "eth0"}, {"wan": 1234}, {"lan": 9}, {"direction": "LanToWan"},
    {"lan_device": "eth0"}, {"socket_type": "udpServer"},
], ids=["wan-device", "wan-port", "lan-port", "lan-to-wan", "lan-device", "socket-type"])
def test_readback_rejects_each_mismatch_of_the_real_shape(sb, kw):
    sb.fixture("rest_applied.json", json.dumps(_rest(**kw)))
    p = sb.run()
    assert p.returncode == 1 and sb.failed()["step"] == "readback"


def test_readback_rejects_flat_shape(sb):
    flat = {"streamConfigs": [{"streamName": "Downlink", "lanConfigDevice": "lo",
            "lanConfigPort": LAN, "wanConfigDevice": "eth1", "wanConfigPort": WAN,
            "isUplink": False}]}
    sb.fixture("rest_applied.json", json.dumps(flat))
    p = sb.run()
    assert p.returncode == 1 and sb.failed()["step"] == "readback"


def test_second_run_is_idempotent(sb):
    assert sb.run().returncode == 0
    files = [
        "opt/aws/groundstation/customer_stream_config.json",
        "etc/sysctl.d/90-sync-receiver.conf",
        "etc/sync_receiver/provision.env",
        "etc/systemd/network/70-eth1.network.d/zz-sync-receiver-no-default-route.conf",
        "etc/systemd/system/sync-receiver-install-scripts.service",
        "etc/systemd/system/sync-receiver-verify-manifest.service",
        "etc/systemd/system/sync-receiver-listener.service",
        "usr/local/sbin/sync_receiver_install_scripts.sh",
    ]
    before = {f: sb.path(f).read_bytes() for f in files}
    assert sb.count("configure_calls") == 1
    p = sb.run()
    assert p.returncode == 0, p.stdout + p.stderr
    after = {f: sb.path(f).read_bytes() for f in files}
    assert before == after
    assert sb.count("configure_calls") == 1  # DDX already shows the stream: not re-created
    assert sb.count("save_calls") == 2       # the saved default is refreshed, harmlessly
    assert sb.failed() is None and sb.marker() is not None


def test_rerun_after_failure_clears_provisioning_failed(sb):
    sb.fixture("configure_fail_first", "99")
    assert sb.run().returncode == 1 and sb.failed() is not None
    (sb.fx / "configure_fail_first").unlink()
    (sb.fx / "configure_calls").unlink()
    assert sb.run().returncode == 0
    assert sb.failed() is None and sb.marker() is not None


def test_stale_marker_is_removed_when_a_rerun_fails(sb):
    assert sb.run().returncode == 0 and sb.marker() is not None
    sb.fixture("eth1_never", "1")
    assert sb.run().returncode == 1
    assert sb.marker() is None and sb.failed()["step"] == "wait_eth1"


def test_marker_content(sb):
    assert sb.run().returncode == 0
    m = sb.marker()
    assert m["ami_id"] == "ami-0da9217abb117f5a1"
    assert m["instance_type"] == "c6i.xlarge"
    assert m["provisioned_at"].endswith("Z") and "T" in m["provisioned_at"]
    assert (m["dataflow_ip"], m["wan_port"], m["lan_port"]) == (DF_IP, WAN, LAN)
    assert m["script_sha256"]["sync_receiver_provision.sh"] == hashlib.sha256(SCRIPT.read_bytes()).hexdigest()


def test_units_written_and_enabled(sb):
    assert sb.run().returncode == 0
    d = sb.path("etc/systemd/system")
    inst = (d / "sync-receiver-install-scripts.service").read_text()
    ver = (d / "sync-receiver-verify-manifest.service").read_text()
    lis = (d / "sync-receiver-listener.service").read_text()
    assert "Before=sync-receiver-verify-manifest.service sync-receiver-listener.service" in inst
    assert "Type=oneshot" in inst and "/usr/local/sbin/sync_receiver_install_scripts.sh" in inst
    assert "Type=oneshot" in ver and "After=sync-receiver-install-scripts.service" in ver
    assert "Restart=always" in lis and "RestartSec=2" in lis
    assert "KillSignal=SIGTERM" in lis and "TimeoutStopSec=20" in lis
    assert "Wants=rtlogic-ddx.service" in lis and "Requires=" not in lis  # survives a DDX restart
    assert "After=rtlogic-ddx.service sync-receiver-install-scripts.service" in lis
    assert (f"--service --bind 127.0.0.1 --port {LAN} --spool /var/lib/sync_receiver/spool") in lis
    assert "0.0.0.0" not in lis and str(WAN) not in lis
    calls = sb.calls()
    assert "systemctl enable sync-receiver-install-scripts.service sync-receiver-verify-manifest.service" in calls
    assert "systemctl enable --now sync-receiver-listener.service" in calls
    assert (sb.path("etc/sync_receiver/provision.env").read_text()
            == f"BUCKET={BUCKET}\nSYNC_PREFIX=software/sync_receiver\n")


# --- the install-scripts helper that provisioning writes ----------------------

STUB_AWS = r"""#!/bin/bash
# aws s3 cp s3://<bucket>/<prefix>/<name> <dest>: copies from $STUB_ROOT/bucket/<name>
echo "aws $*" >> "$STUB_ROOT/aws.log"
[ -f "$STUB_ROOT/fx/aws_down" ] && exit 1
name="${3##*/}"
src="$STUB_ROOT/bucket/$name"
[ -f "$src" ] || exit 1
cp "$src" "$4"
"""


def _helper_run(sb: Sandbox, **extra):
    _write(sb.root / "bin" / "aws", STUB_AWS, True)
    env = sb.env(
        SYNC_ENV_FILE=_u(sb.path("etc/sync_receiver/provision.env")),
        SYNC_SCRIPTS_DIR=_u(sb.root / "opt_scripts"),
        INSTALL_RETRY_SECONDS="2", INSTALL_RETRY_INTERVAL="1",
    )
    env.update({k: str(v) for k, v in extra.items()})
    return _bash([_u(sb.path("usr/local/sbin/sync_receiver_install_scripts.sh"))], env)


def _bucket(sb: Sandbox, files: dict, bad_hash_for=None):
    lines = []
    for name, body in files.items():
        _write(sb.root / "bucket" / name, body)
        h = hashlib.sha256(body.replace("\r\n", "\n").encode()).hexdigest()
        if name == bad_hash_for:
            h = "0" * 64
        lines.append(f"{h}  {name}")
    _write(sb.root / "bucket" / "MANIFEST.sha256", "\n".join(lines) + "\n")


@pytest.fixture
def provisioned(sb):
    assert sb.run().returncode == 0
    return sb


def test_install_helper_installs_verified_files(provisioned):
    sb = provisioned
    _bucket(sb, {"sync_receiver_listen.py": "print('new')\n", "sync_receiver_finish.sh": "echo new\n"})
    p = _helper_run(sb)
    assert p.returncode == 0, p.stdout + p.stderr
    out = sb.root / "opt_scripts"
    assert (out / "sync_receiver_listen.py").read_text() == "print('new')\n"
    assert (out / "sync_receiver_finish.sh").read_text() == "echo new\n"
    assert (out / "MANIFEST.sha256").exists()
    assert "s3://sync-bucket/software/sync_receiver/MANIFEST.sha256" in (sb.root / "aws.log").read_text()


def test_install_helper_keeps_last_good_copy_on_hash_mismatch(provisioned):
    sb = provisioned
    _write(sb.root / "opt_scripts" / "sync_receiver_listen.py", "print('last good')\n")
    _bucket(sb, {"sync_receiver_listen.py": "print('tampered')\n"}, bad_hash_for="sync_receiver_listen.py")
    p = _helper_run(sb)
    assert p.returncode == 0  # never blocks the listener
    assert (sb.root / "opt_scripts" / "sync_receiver_listen.py").read_text() == "print('last good')\n"
    assert "mismatch" in p.stdout


def test_install_helper_retries_then_keeps_last_good_when_s3_is_down(provisioned):
    sb = provisioned
    _write(sb.root / "opt_scripts" / "sync_receiver_listen.py", "print('last good')\n")
    sb.fixture("aws_down", "1")
    p = _helper_run(sb)
    assert p.returncode == 0
    assert (sb.root / "opt_scripts" / "sync_receiver_listen.py").read_text() == "print('last good')\n"
    attempts = len((sb.root / "aws.log").read_text().splitlines())
    assert attempts == 3  # t=0, 1, 2 s: bounded retry, not a single try and not forever
    assert "keeping the last good copy" in p.stdout


# --- static properties ---------------------------------------------------------

def test_script_is_lf_ascii_and_valid_bash():
    raw = SCRIPT.read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")
    assert raw.startswith(b"#!/bin/bash\n")
    p = subprocess.run([BASH, "-n", _u(SCRIPT)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
