#!/bin/bash
# Idempotent first-boot provisioning of the sync receiver (DDX design).
# Fetched from S3 by the thin user data (infra/modules/sync_pipeline/files/
# receiver_user_data.sh.tftpl, sha256 pinned there) and re-runnable over SSM
# (R1.8). Design: .kiro/specs/sync-receiver-ddx/design.md section 5.1 and 5.2.
#
# Usage: sync_receiver_provision.sh <bucket> <dataflow_ip> <wan_port> <lan_port> \
#            [dataflow_device=eth1] [max_wan_rate_bps=4000000000]
#
# Steps, in this order (a failing step writes provisioning.failed and exits 1):
#   wait_eth1       eth1 exists and carries <dataflow_ip> (<= 180 s)
#   network_pin     networkd drop-in: eth1 never installs a default route in the
#                   main table, its source-based routing rule is kept; default
#                   route lives on eth0 only (R2.4, R2.5)
#   sysctl          net.core.rmem_max = 33554432 (R4.10)
#   stream_json     customer_stream_config.json, one downlink stream (R2.1)
#   wait_rest       DDX REST API on localhost:80 (<= 180 s)
#   configure       configure_streams.py, 6 attempts 10 s apart (HTTP 400 while
#                   DDX warms up); skipped when the read-back already matches
#                   (idempotent re-run), then sleep 2 and save_default_config.py
#   readback        REST read-back must show exactly the stream written (R1.7)
#   install_runtime install-scripts helper, env file, three systemd units,
#                   daemon-reload, run the install unit once, enable the listener
#   marker          /var/lib/sync_receiver/provisioned (AMI id, instance type,
#                   UTC time, sha256 of the scripts)
#
# Everything is relative to PROVISION_ROOT (empty on the instance) and the waits
# are overridable through the environment, so tests run the real script in a
# sandbox with stubbed commands. The script runs as root on the instance.
set -u -o pipefail

BUCKET="${1:?bucket}"
DATAFLOW_IP="${2:?dataflow_ip}"
WAN_PORT="${3:?wan_port}"
LAN_PORT="${4:?lan_port}"
DEVICE="${5:-${DATAFLOW_DEVICE:-eth1}}"
MAX_WAN_RATE="${6:-${DDX_MAX_WAN_RATE_BPS:-4000000000}}"

ROOT="${PROVISION_ROOT:-}"
STATE_DIR="${ROOT}/var/lib/sync_receiver"
GS_DIR="${ROOT}/opt/aws/groundstation"
GS_BIN="${GS_BIN:-${GS_DIR}/bin}"
STREAM_JSON="${GS_DIR}/customer_stream_config.json"
SCRIPTS_DIR="${ROOT}/opt/scripts"
NETWORKD_DIR="${ROOT}/etc/systemd/network"
UNIT_DIR="${ROOT}/etc/systemd/system"
SYSCTL_FILE="${ROOT}/etc/sysctl.d/90-sync-receiver.conf"
ENV_DIR="${ROOT}/etc/sync_receiver"
ENV_FILE="${ENV_DIR}/provision.env"
INSTALL_BIN="${ROOT}/usr/local/sbin/sync_receiver_install_scripts.sh"
VERIFY_BIN="${ROOT}/usr/local/sbin/sync_receiver_verify_manifest.sh"
REAL_INSTALL_BIN="/usr/local/sbin/sync_receiver_install_scripts.sh"
REAL_VERIFY_BIN="/usr/local/sbin/sync_receiver_verify_manifest.sh"

REST_URL="${DDX_REST_URL:-http://localhost:80/rest/dataDefender/_attribute/streamConfigs/}"
IMDS_BASE="${IMDS_BASE:-http://169.254.169.254}"
DDX_PYTHON="${DDX_PYTHON:-python3}"
SYNC_PREFIX="software/sync_receiver"

WAIT_ETH1_SECONDS="${WAIT_ETH1_SECONDS:-180}"
WAIT_REST_SECONDS="${WAIT_REST_SECONDS:-180}"
POLL_INTERVAL="${POLL_INTERVAL:-2}"
CONFIGURE_ATTEMPTS="${CONFIGURE_ATTEMPTS:-6}"
CONFIGURE_INTERVAL="${CONFIGURE_INTERVAL:-10}"
SAVE_DELAY="${SAVE_DELAY:-2}"
RMEM_MAX=33554432

CURRENT_STEP="start"

log() {
    printf '{"timestamp":"%s","level":"%s","step":"%s","message":"%s"}\n' \
        "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$1" "$CURRENT_STEP" "$2"
}

fail_step() {
    local reason="$1"
    log ERROR "$reason"
    mkdir -p "$STATE_DIR"
    printf '{"step":"%s","reason":"%s","failed_at":"%s"}\n' \
        "$CURRENT_STEP" "$reason" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \
        > "${STATE_DIR}/provisioning.failed"
    exit 1
}

run_step() {
    CURRENT_STEP="$1"
    log INFO "begin"
    "step_$1" || fail_step "step $1 failed"
    log INFO "done"
}

sha_list() { # sha256 of every file passed, "<hash> <name>" one per line
    local f
    for f in "$@"; do
        [ -f "$f" ] && printf '%s %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$(basename "$f")"
    done
}

# --- wait_eth1 ---------------------------------------------------------------
step_wait_eth1() {
    local waited=0
    while true; do
        if ip -4 addr show dev "$DEVICE" 2>/dev/null | grep -q "inet ${DATAFLOW_IP}/"; then
            return 0
        fi
        [ "$waited" -ge "$WAIT_ETH1_SECONDS" ] && return 1
        sleep "$POLL_INTERVAL"
        waited=$((waited + POLL_INTERVAL))
    done
}

# --- network_pin -------------------------------------------------------------
# Candidate mechanism (design 5.1 step 2, to be proved by the first boot
# evidence and by health check C6 on every PREPASS): a drop-in for the
# ec2-net-utils generated unit of the dataflow device that stops DHCP from
# installing a default route (UseGateway=no). The policy rule and the per-ENI
# table that ec2-net-utils writes are left alone, so replies sourced from the
# dataflow IP keep leaving via eth1.
#
# F3 (live evidence 2026-12-11): the first drop-in was named 10-sync-...conf and
# lost against amazon-ec2-net-utils. systemd.network(5), "Drop-in": drop-ins
# from /etc, /run and /usr/lib are merged SORTED BY FILE NAME across all
# directories, and a later file overrides an earlier one for the same key.
# ec2-net-utils writes /run/systemd/network/70-<dev>.network.d/eni.conf and
# ec2net_policy_4.conf ([DHCPv4] UseGateway=true), and refresh-policy-routes
# regenerates them at runtime. So our drop-in must sort AFTER both: the "zz-"
# prefix does. Only valid keys are used: [DHCPv4] UseGateway= and
# [IPv6AcceptRA] UseGateway= (there is no [DHCPv6] UseGateway; networkd logs
# "Unknown key name"). Refs: systemd.network(5) sections [DHCPv4] UseGateway=,
# [IPv6AcceptRA] UseGateway=, and the drop-in paragraph at the top of the page.
# The explicit [Route] Table=10001 entries are not touched.
step_network_pin() {
    local dropin_dir="${NETWORKD_DIR}/70-${DEVICE}.network.d"
    mkdir -p "$dropin_dir" || return 1
    rm -f "${dropin_dir}/10-sync-receiver-no-default-route.conf"
    cat > "${dropin_dir}/zz-sync-receiver-no-default-route.conf" <<EOF
# Managed by sync_receiver_provision.sh: ${DEVICE} must never carry the default
# route (SSM, S3 and CloudWatch use eth0 + the EIP). Source-based routing kept.
# Named zz-* so it sorts after eni.conf / ec2net_policy_4.conf (see script).
[DHCPv4]
UseGateway=no

[IPv6AcceptRA]
UseGateway=no
EOF
    networkctl reload || log WARN "networkctl reload failed (applies at next boot)"
    # Live effect without waiting for a reboot: drop a default route on the device.
    ip -4 route del default dev "$DEVICE" 2>/dev/null || true
    # Fail loudly if the main table still has a default route via the dataflow device.
    if ip -4 route show default 2>/dev/null | grep -q " dev ${DEVICE}\( \|$\)"; then
        log ERROR "default route still present on ${DEVICE} after networkctl reload"
        return 1
    fi
    return 0
}

# --- sysctl ------------------------------------------------------------------
step_sysctl() {
    mkdir -p "$(dirname "$SYSCTL_FILE")" || return 1
    printf 'net.core.rmem_max = %s\n' "$RMEM_MAX" > "$SYSCTL_FILE" || return 1
    sysctl -w "net.core.rmem_max=${RMEM_MAX}" >/dev/null
}

# --- stream_json -------------------------------------------------------------
step_stream_json() {
    mkdir -p "$GS_DIR" || return 1
    cat > "$STREAM_JSON" <<EOF
{
  "ddx_streams": [
    {
      "streamName": "Downlink",
      "maximumWanRate": ${MAX_WAN_RATE},
      "lanConfigDevice": "lo",
      "lanConfigPort": ${LAN_PORT},
      "wanConfigDevice": "${DEVICE}",
      "wanConfigPort": ${WAN_PORT},
      "isUplink": false
    }
  ]
}
EOF
}

# --- REST helpers ------------------------------------------------------------
rest_get() { curl -sf --max-time 5 "$REST_URL"; }

# Exit 0 only if the REST body holds EXACTLY one stream equal to the one written.
rest_matches() {
    rest_get | EXP_DEV="$DEVICE" EXP_WAN="$WAN_PORT" EXP_LAN="$LAN_PORT" python3 -c '
import json, os, sys
try:
    body = json.load(sys.stdin)
except ValueError:
    sys.exit(1)
# Real DDX attribute model: {"streamConfigs": {"array": [{"structure": {
# "streamDirection": {"value": ..}, "wanConfigs": {"array": [{"structure":
# {"device": {"value": ..}, "port": {"value": ..}}}]}, "lanConfigs": ..}}]}}
def val(node, key):
    return node["structure"][key]["value"]
def only(node, key):
    arr = node["structure"][key]["array"]
    if len(arr) != 1:
        raise ValueError(key)
    return arr[0]
try:
    streams = body["streamConfigs"]["array"]
    if len(streams) != 1:
        sys.exit(1)
    s = streams[0]
    wan = only(s, "wanConfigs")
    lan = only(s, "lanConfigs")
    ok = (
        val(s, "streamDirection") == "WanToLan"
        and val(wan, "device") == os.environ["EXP_DEV"]
        and int(val(wan, "port")) == int(os.environ["EXP_WAN"])
        and val(lan, "device") == "lo"
        and int(val(lan, "port")) == int(os.environ["EXP_LAN"])
        and val(lan, "socketType") == "udpClient"
    )
except (KeyError, TypeError, ValueError, IndexError):
    sys.exit(1)
sys.exit(0 if ok else 1)
'
}

# --- wait_rest ---------------------------------------------------------------
step_wait_rest() {
    local waited=0
    while true; do
        rest_get >/dev/null 2>&1 && return 0
        [ "$waited" -ge "$WAIT_REST_SECONDS" ] && return 1
        sleep "$POLL_INTERVAL"
        waited=$((waited + POLL_INTERVAL))
    done
}

# --- configure (retry) + save ------------------------------------------------
step_configure() {
    local attempt=1 ok=0
    if rest_matches; then
        log INFO "stream already configured, skipping configure_streams.py"
        ok=1
    fi
    while [ "$ok" -eq 0 ] && [ "$attempt" -le "$CONFIGURE_ATTEMPTS" ]; do
        if "$DDX_PYTHON" "${GS_BIN}/configure_streams.py" --configFileName "$STREAM_JSON"; then
            ok=1
        else
            log WARN "configure_streams.py attempt ${attempt}/${CONFIGURE_ATTEMPTS} failed"
            attempt=$((attempt + 1))
            [ "$attempt" -le "$CONFIGURE_ATTEMPTS" ] && sleep "$CONFIGURE_INTERVAL"
        fi
    done
    [ "$ok" -eq 1 ] || return 1
    sleep "$SAVE_DELAY"
    "$DDX_PYTHON" "${GS_BIN}/save_default_config.py"
}

# --- readback ----------------------------------------------------------------
step_readback() {
    rest_matches
}

# --- install_runtime ---------------------------------------------------------
write_install_helper() {
    mkdir -p "$(dirname "$INSTALL_BIN")" || return 1
    cat > "$INSTALL_BIN" <<'HELPER'
#!/bin/bash
# Installed by sync_receiver_provision.sh; run by sync-receiver-install-scripts.service
# before the listener. Pulls software/sync_receiver/* from the sync bucket into
# /opt/scripts, bounded retries, verified against MANIFEST.sha256. If S3 is
# unreachable or a file does not match, the LAST GOOD COPY is kept and the
# script exits 0 (no pre-AOS S3 dependency for the capture path, design 5.2).
set -u -o pipefail
ENV_FILE="${SYNC_ENV_FILE:-/etc/sync_receiver/provision.env}"
# shellcheck disable=SC1090
. "$ENV_FILE"
SCRIPTS_DIR="${SYNC_SCRIPTS_DIR:-/opt/scripts}"
RETRY_SECONDS="${INSTALL_RETRY_SECONDS:-60}"
RETRY_INTERVAL="${INSTALL_RETRY_INTERVAL:-5}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
log() { printf '{"timestamp":"%s","level":"%s","message":"%s"}\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$1" "$2"; }

fetch_all() {
    rm -rf "$TMP/dl"; mkdir -p "$TMP/dl" || return 1
    aws s3 cp "s3://${BUCKET}/${SYNC_PREFIX}/MANIFEST.sha256" "$TMP/dl/MANIFEST.sha256" --only-show-errors || return 1
    local sum name
    while read -r sum name; do
        [ -n "$name" ] || continue
        aws s3 cp "s3://${BUCKET}/${SYNC_PREFIX}/${name}" "$TMP/dl/${name}" --only-show-errors || return 1
    done < "$TMP/dl/MANIFEST.sha256"
    return 0
}

waited=0
fetched=0
while true; do
    if fetch_all; then fetched=1; break; fi
    if [ "$waited" -ge "$RETRY_SECONDS" ]; then break; fi
    sleep "$RETRY_INTERVAL"
    waited=$((waited + RETRY_INTERVAL))
done
if [ "$fetched" -ne 1 ]; then
    log WARN "S3 unreachable after ${waited}s, keeping the last good copy in ${SCRIPTS_DIR}"
    exit 0
fi
if ! (cd "$TMP/dl" && sha256sum -c MANIFEST.sha256 >/dev/null 2>&1); then
    log ERROR "sha256 mismatch against MANIFEST.sha256, keeping the last good copy in ${SCRIPTS_DIR}"
    exit 0
fi
mkdir -p "$SCRIPTS_DIR"
while read -r sum name; do
    [ -n "$name" ] || continue
    install -m 0755 "$TMP/dl/${name}" "${SCRIPTS_DIR}/${name}.new" && mv -f "${SCRIPTS_DIR}/${name}.new" "${SCRIPTS_DIR}/${name}"
    log INFO "installed ${name} sha256=${sum}"
done < "$TMP/dl/MANIFEST.sha256"
install -m 0644 "$TMP/dl/MANIFEST.sha256" "${SCRIPTS_DIR}/MANIFEST.sha256"
exit 0
HELPER
    chmod 0755 "$INSTALL_BIN"
}

write_verify_helper() {
    cat > "$VERIFY_BIN" <<'HELPER'
#!/bin/bash
# Installed by sync_receiver_provision.sh; run by sync-receiver-verify-manifest.service
# between the install unit and the listener. Logs whether /opt/scripts matches
# MANIFEST.sha256 and the sha256 set that is about to run. Always exits 0: a
# mismatch is evidence in the journal, never a reason to stop the capture path.
set -u -o pipefail
SCRIPTS_DIR="${SYNC_SCRIPTS_DIR:-/opt/scripts}"
if [ -f "${SCRIPTS_DIR}/MANIFEST.sha256" ]; then
    if (cd "$SCRIPTS_DIR" && sha256sum -c MANIFEST.sha256 >/dev/null 2>&1); then
        echo "manifest verify: OK"
    else
        echo "manifest verify: MISMATCH"
    fi
else
    echo "manifest verify: NO MANIFEST"
fi
for f in "$SCRIPTS_DIR"/*; do
    [ -f "$f" ] && sha256sum "$f"
done
exit 0
HELPER
    chmod 0755 "$VERIFY_BIN"
}

write_units() {
    mkdir -p "$UNIT_DIR" || return 1
    cat > "${UNIT_DIR}/sync-receiver-install-scripts.service" <<EOF
[Unit]
Description=Pull the sync receiver runtime scripts from S3 (last good copy kept)
After=network-online.target
Wants=network-online.target
Before=sync-receiver-verify-manifest.service sync-receiver-listener.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=${REAL_INSTALL_BIN}
TimeoutStartSec=120

[Install]
WantedBy=multi-user.target
EOF
    cat > "${UNIT_DIR}/sync-receiver-verify-manifest.service" <<EOF
[Unit]
Description=Log the sha256 set of the sync receiver runtime scripts
After=sync-receiver-install-scripts.service
Before=sync-receiver-listener.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=${REAL_VERIFY_BIN}

[Install]
WantedBy=multi-user.target
EOF
    cat > "${UNIT_DIR}/sync-receiver-listener.service" <<EOF
[Unit]
Description=Sync receiver listener (loopback UDP ${LAN_PORT} from the DDX)
After=rtlogic-ddx.service sync-receiver-install-scripts.service sync-receiver-verify-manifest.service
Wants=rtlogic-ddx.service sync-receiver-install-scripts.service sync-receiver-verify-manifest.service

[Service]
Type=simple
RuntimeDirectory=sync_receiver
RuntimeDirectoryPreserve=yes
ExecStart=/usr/bin/python3 /opt/scripts/sync_receiver_listen.py --service --bind 127.0.0.1 --port ${LAN_PORT} --spool /var/lib/sync_receiver/spool
Restart=always
RestartSec=2
KillSignal=SIGTERM
TimeoutStopSec=20

[Install]
WantedBy=multi-user.target
EOF
}

step_install_runtime() {
    mkdir -p "$SCRIPTS_DIR" "${STATE_DIR}/spool" "$ENV_DIR" || return 1
    cat > "$ENV_FILE" <<EOF
BUCKET=${BUCKET}
SYNC_PREFIX=${SYNC_PREFIX}
EOF
    write_install_helper || return 1
    write_verify_helper || return 1
    write_units || return 1
    systemctl daemon-reload || return 1
    systemctl enable sync-receiver-install-scripts.service sync-receiver-verify-manifest.service || return 1
    systemctl start sync-receiver-install-scripts.service || return 1
    systemctl enable --now sync-receiver-listener.service || return 1
}

# --- marker ------------------------------------------------------------------
imds_get() {
    local token
    token=$(curl -sf --max-time 2 -X PUT "${IMDS_BASE}/latest/api/token" \
        -H "X-aws-ec2-metadata-token-ttl-seconds: 60" 2>/dev/null) || return 1
    curl -sf --max-time 2 -H "X-aws-ec2-metadata-token: ${token}" "${IMDS_BASE}/latest/meta-data/$1"
}

step_marker() {
    local ami itype hashes="" line first=1
    ami=$(imds_get ami-id) || ami="unknown"
    itype=$(imds_get instance-type) || itype="unknown"
    while read -r line; do
        [ -n "$line" ] || continue
        [ "$first" -eq 1 ] || hashes="${hashes},"
        hashes="${hashes}\"${line#* }\":\"${line%% *}\""
        first=0
    done < <(sha_list "$0" "$SCRIPTS_DIR"/*)
    mkdir -p "$STATE_DIR" || return 1
    printf '{"ami_id":"%s","instance_type":"%s","provisioned_at":"%s","dataflow_ip":"%s","wan_port":%s,"lan_port":%s,"script_sha256":{%s}}\n' \
        "$ami" "$itype" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$DATAFLOW_IP" "$WAN_PORT" "$LAN_PORT" "$hashes" \
        > "${STATE_DIR}/provisioned" || return 1
    rm -f "${STATE_DIR}/provisioning.failed"
}

# --- main --------------------------------------------------------------------
mkdir -p "$STATE_DIR"
# A re-run starts clean: a stale marker must not vouch for a half-done run.
rm -f "${STATE_DIR}/provisioned"
for s in wait_eth1 network_pin sysctl stream_json wait_rest configure readback install_runtime marker; do
    run_step "$s"
done
CURRENT_STEP="complete"
log INFO "provisioning complete"
exit 0
