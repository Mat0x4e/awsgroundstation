"""Render test for scripts/receiver_user_data.sh.tftpl (spec sync-receiver-ddx, task 9.2).

A small renderer implements the Terraform template syntax the file is allowed to use:
`${name}` interpolation and `$${` as an escaped literal. Any other directive (`%{`) or an
unknown / unused variable fails the render, so the template cannot silently drift from
the variables the Terraform side passes to templatefile().

R1/R2 guarantees asserted on the rendered user data (and on the provisioning script it
runs, because design 5.1 keeps the real work there): eth1 pinned as dataflow device,
default route on eth0 only, configure_streams retry, ordering before the NIC re-pin
unit, sha256 of the provisioning script embedded, LF only, ASCII only.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "scripts" / "receiver_user_data.sh.tftpl"
PROVISION = ROOT / "scripts" / "sync_receiver_provision.sh"

VARIABLES = {
    "sync_bucket": "sync-bucket-test",
    "receiver_dataflow_ip": "172.31.23.74",
    "receiver_wan_port": "55888",
    "receiver_lan_port": "50000",
    "receiver_dataflow_device": "eth1",
    "ddx_max_wan_rate_bps": "4000000000",
    "provision_sha256": "a" * 64,
}


def render(raw: bytes, variables=None) -> str:
    variables = VARIABLES if variables is None else variables
    text = raw.decode("ascii")
    if "%{" in text.replace("$${", ""):
        raise ValueError("template directives (%{...}) are not supported")
    used = set()

    def sub(match):
        if match.group(0) == "$${":
            return "${"
        name = match.group(1)
        if name not in variables:
            raise KeyError("unknown template variable: " + name)
        used.add(name)
        return str(variables[name])

    out = re.sub(r"\$\$\{|\$\{([A-Za-z_][A-Za-z0-9_]*)\}", sub, text)
    unused = set(variables) - used
    if unused:
        raise ValueError("variables passed but not used: " + ", ".join(sorted(unused)))
    if "${" in out:
        raise ValueError("unrendered interpolation left in output")
    return out


@pytest.fixture(scope="module")
def raw():
    return TEMPLATE.read_bytes()


@pytest.fixture(scope="module")
def rendered(raw):
    return render(raw)


def test_template_bytes_are_ascii_and_lf(raw):
    assert b"\r" not in raw
    raw.decode("ascii")  # raises on any non-ASCII byte
    assert raw.startswith(b"#!/bin/bash\n")


def test_rendered_bytes_are_ascii_and_lf(rendered):
    assert "\r" not in rendered
    rendered.encode("ascii")


def test_all_variables_are_used_and_none_unknown(raw):
    # render() raises on an unknown or an unused variable.
    render(raw)
    with pytest.raises(KeyError):
        render(raw, {k: v for k, v in VARIABLES.items() if k != "sync_bucket"})
    with pytest.raises(ValueError):
        render(raw, dict(VARIABLES, extra_unused="x"))


def test_values_are_embedded(rendered):
    assert 'BUCKET="sync-bucket-test"' in rendered
    assert 'DATAFLOW_IP="172.31.23.74"' in rendered
    assert 'WAN_PORT="55888"' in rendered
    assert 'LAN_PORT="50000"' in rendered
    assert 'MAX_WAN_RATE_BPS="4000000000"' in rendered


def test_provision_sha256_embedded_and_checked_before_run(rendered):
    assert 'PROVISION_SHA256="' + "a" * 64 + '"' in rendered
    check = rendered.index("sha256sum -c")
    run = rendered.index('"$PROVISION_LOCAL" "$BUCKET"')
    assert check < run
    assert "does not match" in rendered  # mismatch is a hard failure


def test_s3_wait_precedes_fetch(rendered):
    wait = rendered.index("aws s3api head-object")
    fetch = rendered.index("aws s3 cp")
    assert wait < fetch
    assert "S3_WAIT_SECONDS=300" in rendered


def test_eth1_pinned_as_dataflow_device(rendered):
    assert 'DATAFLOW_DEVICE="eth1"' in rendered
    assert "export DATAFLOW_DEVICE" in rendered
    # the device is passed to the provisioning script as an explicit argument
    assert '"$LAN_PORT" "$DATAFLOW_DEVICE" "$MAX_WAN_RATE_BPS"' in rendered
    # and it is not hard-coded to anything else in the stream/route logic
    assert "eth2" not in rendered


def test_default_route_expected_on_eth0_only(rendered):
    assert "ip -4 route show default" in rendered
    assert "expected eth0 only" in rendered
    assert 'grep -q "dev $DATAFLOW_DEVICE"' in rendered


def test_provision_script_pins_route_off_dataflow_device():
    script = PROVISION.read_text(encoding="ascii")
    assert "UseGateway=no" in script
    assert 'ip -4 route del default dev "$DEVICE"' in script


def test_configure_streams_retry(rendered):
    assert "export CONFIGURE_ATTEMPTS=6" in rendered
    assert "export CONFIGURE_INTERVAL=10" in rendered
    script = PROVISION.read_text(encoding="ascii")
    assert re.search(r"CONFIGURE_ATTEMPTS=\"\$\{CONFIGURE_ATTEMPTS:-6\}\"", script)
    assert "configure_streams.py" in script
    assert "attempt=$((attempt + 1))" in script


def test_ordering_before_nic_firstboot_unit(rendered):
    dropin = rendered.index("ddx-stream-nic-firstboot.service.d")
    after = rendered.index("After=cloud-final.service")
    reload_ = rendered.index("systemctl daemon-reload")
    provision = rendered.index('"$PROVISION_LOCAL" "$BUCKET"')
    # drop-in written and loaded before provisioning saves the stream
    assert dropin < after < reload_ < provision


def test_provision_invocation_matches_script_usage(rendered):
    usage = re.search(
        r"Usage: sync_receiver_provision\.sh <bucket> <dataflow_ip> <wan_port> <lan_port>"
        r" \\\n#\s+\[dataflow_device=eth1\] \[max_wan_rate_bps=4000000000\]",
        PROVISION.read_text(encoding="ascii"),
    )
    assert usage, "provision usage line changed: update the template call"
    assert (
        '"$PROVISION_LOCAL" "$BUCKET" "$DATAFLOW_IP" "$WAN_PORT" "$LAN_PORT"'
        ' "$DATAFLOW_DEVICE" "$MAX_WAN_RATE_BPS"' in rendered
    )
