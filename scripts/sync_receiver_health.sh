#!/bin/bash
# Read-only readiness checks C1..C7 for the sync receiver (DDX design).
# Deployed to /opt/scripts/sync_receiver_health.sh and run over SSM Run Command
# by the receiver_arm Lambda during the PREPASS verify loop
# (.kiro/specs/sync-receiver-ddx/design.md section 5.6).
#
# Usage: sync_receiver_health.sh <contact_id> <dataflow_ip> <wan_port> <lan_port>
#
# Prints ONE JSON object on stdout; exits 0 only if every check passes.
# Nothing is changed on the instance. Every check runs even if an earlier one
# fails, so the JSON always names all failing checks.
#
# Checks:
#   C1 rtlogic-ddx active                       C5 status.json contact_id == expected
#   C2 DDX stream: eth1/WAN port -> lo/LAN port  C6 default route only on eth0 AND
#   C3 <dataflow_ip>:<wan> bound (ss -lunH)         source-route lookup leaves via eth1
#   C4 listener active, heartbeat < 15 s, bound  C7 provisioned present, no provisioning.failed
#
# Paths/URLs are overridable through the environment for tests; the defaults are
# the real instance locations. Python used for JSON is 3.9 compatible.

set -u -o pipefail

CONTACT_ID="${1:?contact_id}"
DATAFLOW_IP="${2:?dataflow_ip}"
WAN_PORT="${3:?wan_port}"
LAN_PORT="${4:?lan_port}"

STATUS_FILE="${SYNC_STATUS_FILE:-/run/sync_receiver/status.json}"
STATE_DIR="${SYNC_STATE_DIR:-/var/lib/sync_receiver}"
SCRIPTS_DIR="${SYNC_SCRIPTS_DIR:-/opt/scripts}"
UPTIME_FILE="${SYNC_UPTIME_FILE:-/proc/uptime}"
REST_URL="${DDX_REST_URL:-http://localhost:80/rest/dataDefender/_attribute/streamConfigs/}"
IMDS_BASE="${IMDS_BASE:-http://169.254.169.254}"
DATAFLOW_DEVICE="${DATAFLOW_DEVICE:-eth1}"
HEARTBEAT_MAX_AGE="${HEARTBEAT_MAX_AGE:-15}"

# Per-check result: R_<id> = pass|fail, D_<id> = short detail for the JSON.
declare -A R D

record() { # id result detail
    R["$1"]="$2"
    D["$1"]="$3"
}

# --- C1 ----------------------------------------------------------------------
c1() {
    local s
    s=$(systemctl is-active rtlogic-ddx 2>/dev/null) || true
    if [ "$s" = "active" ]; then
        record C1 pass "rtlogic-ddx active"
    else
        record C1 fail "rtlogic-ddx is '${s:-unknown}'"
    fi
}

# --- C2 ----------------------------------------------------------------------
c2() {
    local body verdict
    body=$(curl -sS --max-time 10 "$REST_URL" 2>&1) || {
        record C2 fail "DDX REST unreachable"
        return
    }
    verdict=$(REST_BODY="$body" WAN="$WAN_PORT" LAN="$LAN_PORT" DEV="$DATAFLOW_DEVICE" python3 - <<'PY'
import json, os
try:
    doc = json.loads(os.environ["REST_BODY"])
except ValueError:
    print("fail:REST answer is not JSON")
    raise SystemExit
# Real DDX attribute model: streamConfigs.array[].structure.{streamName,
# streamDirection, wanConfigs.array[].structure.{device,port},
# lanConfigs.array[].structure.{device,port,socketType}}, each leaf {"value": ..}.
def val(node, key):
    return node["structure"][key]["value"]
def same(a, b):
    return str(a) == str(b)
try:
    streams = doc["streamConfigs"]["array"]
    if not isinstance(streams, list):
        raise TypeError("array")
except (KeyError, TypeError):
    print("fail:REST answer is not the DDX attribute model")
    raise SystemExit
seen = []
for s in streams:
    try:
        direction = val(s, "streamDirection")
        for w in s["structure"]["wanConfigs"]["array"]:
            for l in s["structure"]["lanConfigs"]["array"]:
                seen.append("%s:%s->%s:%s" % (val(w, "device"), val(w, "port"),
                                               val(l, "device"), val(l, "port")))
                if (direction == "WanToLan"
                        and val(w, "device") == os.environ["DEV"]
                        and same(val(w, "port"), os.environ["WAN"])
                        and val(l, "device") == "lo"
                        and same(val(l, "port"), os.environ["LAN"])
                        and val(l, "socketType") == "udpClient"):
                    print("pass:stream %s %s:%s -> lo:%s" % (
                        val(s, "streamName"), os.environ["DEV"], os.environ["WAN"], os.environ["LAN"]))
                    raise SystemExit
    except (KeyError, TypeError):
        seen.append("malformed")
print("fail:no matching stream (seen: %s)" % (", ".join(seen) or "none"))
PY
    ) || verdict="fail:python helper error"
    record C2 "${verdict%%:*}" "${verdict#*:}"
}

# --- C3 ----------------------------------------------------------------------
c3() {
    if ss -lunH 2>/dev/null | awk -v want="${DATAFLOW_IP}:${WAN_PORT}" '$4 == want { f = 1 } END { exit !f }'; then
        record C3 pass "${DATAFLOW_IP}:${WAN_PORT} bound"
    else
        record C3 fail "${DATAFLOW_IP}:${WAN_PORT} not bound"
    fi
}

# --- C4 ----------------------------------------------------------------------
c4() {
    local unit verdict
    unit=$(systemctl is-active sync-receiver-listener 2>/dev/null) || true
    if [ "$unit" != "active" ]; then
        record C4 fail "listener unit is '${unit:-unknown}'"
        return
    fi
    if [ ! -f "$STATUS_FILE" ]; then
        record C4 fail "status.json missing"
        return
    fi
    verdict=$(STATUS_FILE="$STATUS_FILE" MAXAGE="$HEARTBEAT_MAX_AGE" python3 - <<'PY'
import json, os, time
try:
    with open(os.environ["STATUS_FILE"]) as fh:
        st = json.load(fh)
    age = time.time() - float(st["heartbeat"])
except (OSError, ValueError, KeyError, TypeError) as exc:
    print("fail:status.json unreadable (%s)" % exc)
    raise SystemExit
if age >= float(os.environ["MAXAGE"]):
    print("fail:heartbeat %.0f s old" % age)
elif st.get("bound") is not True:
    print("fail:listener not bound")
else:
    print("pass:heartbeat %.0f s old, bind %s" % (age, st.get("bind")))
PY
    ) || verdict="fail:python helper error"
    if [ "${verdict%%:*}" = "pass" ]; then
        if ss -lunH 2>/dev/null | awk -v want="127.0.0.1:${LAN_PORT}" '$4 == want { f = 1 } END { exit !f }'; then
            record C4 pass "${verdict#*:}"
        else
            record C4 fail "127.0.0.1:${LAN_PORT} not in ss"
        fi
    else
        record C4 fail "${verdict#*:}"
    fi
}

# --- C5 ----------------------------------------------------------------------
c5() {
    local verdict
    verdict=$(STATUS_FILE="$STATUS_FILE" WANT="$CONTACT_ID" python3 - <<'PY'
import json, os
try:
    with open(os.environ["STATUS_FILE"]) as fh:
        got = json.load(fh).get("contact_id")
except (OSError, ValueError, AttributeError) as exc:
    print("fail:status.json unreadable (%s)" % exc)
    raise SystemExit
if got == os.environ["WANT"]:
    print("pass:contact_id %s" % got)
else:
    print("fail:contact_id is %r, expected %r" % (got, os.environ["WANT"]))
PY
    ) || verdict="fail:python helper error"
    record C5 "${verdict%%:*}" "${verdict#*:}"
}

# --- C6 ----------------------------------------------------------------------
# Two independent facts: (a) the ONLY default route is on eth0 (a default route
# on eth1 sends replies out the wrong NIC); (b) a lookup sourced from the
# dataflow IP still leaves via eth1 (the source rule is kept).
c6() {
    local devs probe route_dev addr_line
    devs=$(ip -4 route show default 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | sort -u | tr '\n' ' ')
    devs="${devs% }"
    if [ "$devs" != "eth0" ]; then
        record C6 fail "default route devices: '${devs:-none}' (want only eth0)"
        return
    fi
    addr_line=$(ip -4 -o addr show dev "$DATAFLOW_DEVICE" 2>/dev/null | awk '{print $4}' | grep -F "${DATAFLOW_IP}/" | head -n 1)
    probe=$(CIDR="$addr_line" python3 - <<'PY'
import ipaddress, os
try:
    net = ipaddress.ip_interface(os.environ["CIDR"]).network
    print(net.network_address + 1)
except ValueError:
    pass
PY
    ) || probe=""
    if [ -z "$probe" ]; then
        record C6 fail "cannot derive a probe address on $DATAFLOW_DEVICE for $DATAFLOW_IP"
        return
    fi
    route_dev=$(ip -4 route get "$probe" from "$DATAFLOW_IP" 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n 1)
    if [ "$route_dev" = "$DATAFLOW_DEVICE" ]; then
        record C6 pass "default only eth0; ${DATAFLOW_IP} -> ${probe} via ${route_dev}"
    else
        record C6 fail "source lookup from ${DATAFLOW_IP} to ${probe} uses '${route_dev:-none}', want ${DATAFLOW_DEVICE}"
    fi
}

# --- C7 ----------------------------------------------------------------------
c7() {
    if [ -e "$STATE_DIR/provisioning.failed" ]; then
        record C7 fail "provisioning.failed: $(head -c 200 "$STATE_DIR/provisioning.failed" 2>/dev/null | tr -d '\n"\\')"
    elif [ ! -e "$STATE_DIR/provisioned" ]; then
        record C7 fail "provisioned marker missing"
    else
        record C7 pass "provisioned"
    fi
}

c1; c2; c3; c4; c5; c6; c7

# --- context: AMI id, uptime, script hashes ------------------------------------
AMI_ID="unknown"
INSTANCE_TYPE="unknown"
token=$(curl -sS --max-time 2 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' "$IMDS_BASE/latest/api/token" 2>/dev/null) || token=""
if [ -n "$token" ]; then
    AMI_ID=$(curl -sS --max-time 2 -H "X-aws-ec2-metadata-token: $token" "$IMDS_BASE/latest/meta-data/ami-id" 2>/dev/null) || AMI_ID="unknown"
    INSTANCE_TYPE=$(curl -sS --max-time 2 -H "X-aws-ec2-metadata-token: $token" "$IMDS_BASE/latest/meta-data/instance-type" 2>/dev/null) || INSTANCE_TYPE="unknown"
fi

export CONTACT_ID AMI_ID INSTANCE_TYPE SCRIPTS_DIR UPTIME_FILE
for id in C1 C2 C3 C4 C5 C6 C7; do
    export "CHK_${id}_R=${R[$id]}" "CHK_${id}_D=${D[$id]}"
done

python3 - <<'PY'
import hashlib, json, os, sys

checks = {}
for i in range(1, 8):
    cid = "C%d" % i
    checks[cid] = {"ok": os.environ["CHK_%s_R" % cid] == "pass",
                   "detail": os.environ["CHK_%s_D" % cid]}
failed = [c for c, v in checks.items() if not v["ok"]]

hashes = {}
sdir = os.environ["SCRIPTS_DIR"]
try:
    for name in sorted(os.listdir(sdir)):
        path = os.path.join(sdir, name)
        if os.path.isfile(path):
            with open(path, "rb") as fh:
                hashes[name] = hashlib.sha256(fh.read()).hexdigest()
except OSError:
    pass

try:
    with open(os.environ["UPTIME_FILE"]) as fh:
        uptime = float(fh.read().split()[0])
except (OSError, ValueError, IndexError):
    uptime = None

out = {
    "ok": not failed,
    "contact_id": os.environ["CONTACT_ID"],
    "failed": failed,
    "checks": checks,
    "ami_id": os.environ["AMI_ID"],
    "instance_type": os.environ["INSTANCE_TYPE"],
    "uptime_seconds": uptime,
    "scripts_sha256": hashes,
}
print(json.dumps(out, sort_keys=True))
sys.exit(0 if not failed else 1)
PY
exit $?
