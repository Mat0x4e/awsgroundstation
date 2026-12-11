#!/bin/bash
# Finishes a sync receiver contact: asks the listener service to rotate (close
# the current spool segment), builds an evidence bundle and uploads evidence,
# the raw UDP tee and the frame capture to S3. Deployed to
# /opt/scripts/sync_receiver_finish.sh. Executed via SSM Run Command by the
# FinishReceiver state in infra/modules/sync_pipeline/step_functions.tf, shortly
# after LOS (design: .kiro/specs/sync-receiver-ddx/design.md section 5.7).
#
# Since 2026-11-20 the receiver does NOT run RT-STPS (architecture principle
# "converge at the first common artifact", docs/ARCHITECTURE.md). The capture
# goes to <bucket>/contacts/<date>/<contact>/cadu/combined.cadu and the shared
# aggregation Batch job (scripts/aggregation_entrypoint.sh) runs RT-STPS + CSPP
# on it, with CADU_PREFIX=cadu and PN_ENCODED=true: the demod/decode
# UncodedFramesEgress stream has NOT been PN-derandomized nor Reed-Solomon
# corrected (see infra/modules/sync_pipeline/groundstation.tf).
#
# Usage: sync_receiver_finish.sh <bucket> <contact_id> <contact_date> [outcome]
#   outcome = completed (default) | failed
#
# Order (R6.3): evidence bundle -> raw tee -> frame capture. Evidence and raw
# uploads are best-effort and never block the frame upload. `.uploaded` is
# written in the segment only after a successful frame upload.
#
# Exit codes: 0 ok; 1 outcome=completed and the frame capture is empty/missing,
# or the frame upload failed; 2 bad arguments. With outcome=failed an empty
# capture is NOT a failure (evidence is the product of a failed contact).
# The listener keeps running; the state machine stops the instance next.
#
# Paths and the rotation wait are overridable through the environment for
# tests; the defaults are the real instance locations.
#
# NOTE: Ensure this file is executable after deployment:
#   chmod +x /opt/scripts/sync_receiver_finish.sh

set -euo pipefail

BUCKET="${1:?bucket}"
CONTACT_ID="${2:?contact_id}"
CONTACT_DATE="${3:?contact_date}"
OUTCOME="${4:-completed}"

LOG_FILE="${FINISH_LOG_FILE:-/var/log/sync_receiver_finish.log}"
# LOG_FILE stays the cumulative local history; RUN_LOG holds only this run and is
# what gets uploaded (F7: the uploaded log must not carry earlier contacts).
RUN_LOG="${LOG_FILE}.run"
: > "$RUN_LOG"
KMS_KEY_ID="${KMS_KEY_ID:-70451aac-a58c-4a93-be24-4587cd55a795}"
SPOOL_DIR="${SYNC_SPOOL_DIR:-/var/lib/sync_receiver/spool}"
RUN_DIR="${SYNC_RUN_DIR:-/run/sync_receiver}"
STATE_DIR="${SYNC_STATE_DIR:-/var/lib/sync_receiver}"
SCRIPTS_DIR="${SYNC_SCRIPTS_DIR:-/opt/scripts}"
EVIDENCE_TMP="${EVIDENCE_TMP:-/var/tmp}"
ROTATE_WAIT_SECONDS="${ROTATE_WAIT_SECONDS:-15}"
EVIDENCE_CAP_BYTES=$((50 * 1024 * 1024))
PER_FILE_CAP_BYTES=$((4 * 1024 * 1024))
REST_URL="${DDX_REST_URL:-http://localhost:80/rest/dataDefender/_attribute/streamConfigs/}"
REST_BASE="${DDX_REST_BASE:-http://localhost:80/rest/}"
IMDS_BASE="${IMDS_BASE:-http://169.254.169.254}"
S3_PREFIX="s3://${BUCKET}/contacts/${CONTACT_DATE}/${CONTACT_ID}"

log_json() {
    local level="$1"
    local message="$2"
    local timestamp
    timestamp=$(date -u '+%Y-%m-%dT%H:%M:%SZ')
    printf '{"timestamp":"%s","level":"%s","contact_id":"%s","message":"%s"}\n' \
        "$timestamp" "$level" "$CONTACT_ID" "$message" | tee -a "$LOG_FILE" "$RUN_LOG"
}

# Runs on EVERY exit, including the failure exits (R6 / design 5.7 step 6).
upload_logs() {
    aws s3 cp "$RUN_LOG" "${S3_PREFIX}/logs/sync_receiver_finish.log" \
        --sse aws:kms --sse-kms-key-id "$KMS_KEY_ID" >/dev/null 2>&1 || true
}
trap upload_logs EXIT

# Contact ids are used in paths: same syntax the listener accepts.
if ! [[ "$CONTACT_ID" =~ ^[A-Za-z0-9-]{1,64}$ ]]; then
    log_json "ERROR" "Invalid contact id syntax"
    exit 2
fi
if [ "$OUTCOME" != "completed" ] && [ "$OUTCOME" != "failed" ]; then
    log_json "ERROR" "Invalid outcome ${OUTCOME} (want completed or failed)"
    exit 2
fi

log_json "INFO" "Finishing contact=${CONTACT_ID} date=${CONTACT_DATE} bucket=${BUCKET} outcome=${OUTCOME}"

# =============================================================================
# Step 1: Ask the listener service to rotate and wait for the rotation record.
# The old record is removed first so that its mere existence proves the
# rotation happened after this request.
# =============================================================================
ROTATION_FILE="${RUN_DIR}/last_rotation.json"
rm -f "$ROTATION_FILE"
if systemctl kill -s USR1 sync-receiver-listener 2>/dev/null; then
    waited=0
    max_ticks=$((ROTATE_WAIT_SECONDS * 2))
    while [ ! -f "$ROTATION_FILE" ] && [ "$waited" -lt "$max_ticks" ]; do
        sleep 0.5
        waited=$((waited + 1))
    done
    if [ -f "$ROTATION_FILE" ]; then
        log_json "INFO" "Listener rotated: $(tr -d '\n"' < "$ROTATION_FILE")"
    else
        log_json "WARN" "No rotation record after ${ROTATE_WAIT_SECONDS}s -- proceeding with what is on disk"
    fi
else
    log_json "WARN" "Listener not running (systemctl kill failed) -- proceeding with what is on disk"
fi

# =============================================================================
# Step 2: Select the segment: spool/<contact>/, else adopt the newest
# unassigned-* (WARN, recorded as adopted_from in the evidence).
# =============================================================================
SEGMENT_DIR="${SPOOL_DIR}/${CONTACT_ID}"
ADOPTED_FROM=""
if [ ! -d "$SEGMENT_DIR" ]; then
    newest=""
    for d in "$SPOOL_DIR"/unassigned-*; do
        [ -d "$d" ] || continue
        # names embed a compact UTC timestamp: lexical order is time order
        if [ -z "$newest" ] || [[ "$d" > "$newest" ]]; then
            newest="$d"
        fi
    done
    if [ -n "$newest" ]; then
        SEGMENT_DIR="$newest"
        ADOPTED_FROM="$(basename "$newest")"
        log_json "WARN" "No segment for the contact -- adopting ${ADOPTED_FROM}"
    else
        log_json "WARN" "No segment for the contact and no unassigned segment"
        SEGMENT_DIR=""
    fi
fi
CAPTURE_FILE=""
RAW_CAPTURE_FILE=""
if [ -n "$SEGMENT_DIR" ]; then
    CAPTURE_FILE="${SEGMENT_DIR}/combined.cadu"
    RAW_CAPTURE_FILE="${SEGMENT_DIR}/raw_capture.bin"
fi

# =============================================================================
# Step 3: Evidence bundle (best-effort, capped at 50 MB). Only fixed, explicit
# sources are read. IMDS: ami-id and instance-type ONLY; the credential paths
# (meta-data/iam/...) are never requested.
# =============================================================================
EV_DIR=""
EV_TARBALL=""

# collect <name> <command...>: output (tail-capped) into the bundle, never fails.
collect() {
    local name="$1"
    shift
    { "$@" 2>&1 || true; } | tail -c "$PER_FILE_CAP_BYTES" > "${EV_DIR}/${name}" || true
}
# collect_file <name> <path>
collect_file() {
    if [ -f "$2" ]; then
        tail -c "$PER_FILE_CAP_BYTES" "$2" > "${EV_DIR}/$1" 2>/dev/null || true
    fi
}

build_evidence() {
    EV_DIR="${EVIDENCE_TMP}/sync_receiver_evidence_${CONTACT_ID}"
    EV_TARBALL="${EVIDENCE_TMP}/sync_receiver_evidence_${CONTACT_ID}.tar.gz"
    rm -rf "$EV_DIR" "$EV_TARBALL"
    mkdir -p "$EV_DIR"

    collect_file cloud-init.log /var/log/cloud-init.log
    collect_file cloud-init-output.log /var/log/cloud-init-output.log
    collect_file user-data.log /var/log/user-data.log
    collect_file provisioned "${STATE_DIR}/provisioned"
    collect_file provisioning.failed "${STATE_DIR}/provisioning.failed"
    collect journal-rtlogic-ddx.txt journalctl -u rtlogic-ddx -b --no-pager
    collect journal-listener.txt journalctl -u sync-receiver-listener -b --no-pager
    collect journal-install-scripts.txt journalctl -u sync-receiver-install-scripts -b --no-pager
    collect ddx-streams.json curl -sS --max-time 10 "$REST_URL"
    # DDX statistics (DR-1 14.7 / U6): best-effort, a failed curl never fails finish.
    local attr
    for attr in streamStatuses overviewStatus healthStatus healthStatusMsg compositeStatus compositeStatusMsg; do
        collect "ddx-${attr}.json" curl -sS --max-time 10 "${REST_BASE}dataDefender/_attribute/${attr}/"
    done
    collect ddx-projectVersion.json curl -sS --max-time 10 "${REST_BASE}systemMonitor/_attribute/projectVersion/"
    collect_file status.json "${RUN_DIR}/status.json"
    collect_file last_rotation.json "${RUN_DIR}/last_rotation.json"
    if [ -n "$SEGMENT_DIR" ]; then
        collect_file segment.json "${SEGMENT_DIR}/segment.json"
    fi
    collect ip-addr.txt ip -d addr
    collect ip-route.txt ip -d route
    collect ip-rule.txt ip -d rule
    collect ss-lunp.txt ss -lunp
    collect udp-counters.txt cat /proc/net/snmp
    collect failed-units.txt systemctl --failed --no-pager
    collect scripts-sha256.txt bash -c 'cd "$1" 2>/dev/null && sha256sum -- *' _ "$SCRIPTS_DIR"

    local token ami itype
    token=$(curl -sS --max-time 2 -X PUT -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' \
        "${IMDS_BASE}/latest/api/token" 2>/dev/null) || token=""
    ami="unknown"
    itype="unknown"
    if [ -n "$token" ]; then
        ami=$(curl -sS --max-time 2 -H "X-aws-ec2-metadata-token: ${token}" \
            "${IMDS_BASE}/latest/meta-data/ami-id" 2>/dev/null) || ami="unknown"
        itype=$(curl -sS --max-time 2 -H "X-aws-ec2-metadata-token: ${token}" \
            "${IMDS_BASE}/latest/meta-data/instance-type" 2>/dev/null) || itype="unknown"
    fi
    printf '{"contact_id":"%s","outcome":"%s","adopted_from":"%s","segment":"%s","ami_id":"%s","instance_type":"%s","finished_at":"%s"}\n' \
        "$CONTACT_ID" "$OUTCOME" "$ADOPTED_FROM" "$(basename "${SEGMENT_DIR:-none}")" \
        "$ami" "$itype" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" > "${EV_DIR}/finish_context.json"

    tar -czf "$EV_TARBALL" -C "$EVIDENCE_TMP" "sync_receiver_evidence_${CONTACT_ID}"
    local size
    size=$(stat -c %s "$EV_TARBALL")
    if [ "$size" -gt "$EVIDENCE_CAP_BYTES" ]; then
        log_json "WARN" "Evidence bundle is ${size} bytes (cap ${EVIDENCE_CAP_BYTES}) -- not uploaded"
        return 1
    fi
}

if build_evidence; then
    log_json "INFO" "Uploading evidence bundle to ${S3_PREFIX}/evidence/"
    if aws s3 cp "$EV_TARBALL" "${S3_PREFIX}/evidence/evidence.tar.gz" \
        --sse aws:kms --sse-kms-key-id "$KMS_KEY_ID"; then
        log_json "INFO" "Evidence upload complete"
    else
        log_json "WARN" "Evidence upload failed -- continuing"
    fi
else
    log_json "WARN" "Evidence bundle could not be built -- continuing"
fi
if [ -n "$EV_DIR" ]; then
    rm -rf "$EV_DIR" "$EV_TARBALL"
fi

# =============================================================================
# Step 4: Raw UDP tee (best effort): the only copy of what arrived.
# =============================================================================
if [ -n "$RAW_CAPTURE_FILE" ] && [ -s "$RAW_CAPTURE_FILE" ]; then
    log_json "INFO" "Uploading raw UDP tee capture to ${S3_PREFIX}/raw/"
    if aws s3 cp "$RAW_CAPTURE_FILE" "${S3_PREFIX}/raw/raw_capture.bin" \
        --sse aws:kms --sse-kms-key-id "$KMS_KEY_ID"; then
        log_json "INFO" "Raw capture upload complete"
    else
        log_json "WARN" "Raw capture upload failed -- continuing with the parsed capture upload"
    fi
else
    log_json "INFO" "No raw tee capture found -- skipping raw/ upload"
fi

# =============================================================================
# Step 5: Frame capture for the shared aggregation chain
# =============================================================================
if [ -z "$CAPTURE_FILE" ] || [ ! -s "$CAPTURE_FILE" ]; then
    if [ "$OUTCOME" = "failed" ]; then
        log_json "WARN" "Frame capture missing or empty -- expected for outcome=failed, evidence uploaded"
        exit 0
    fi
    log_json "ERROR" "Frame capture missing or empty -- nothing for the aggregation job"
    exit 1
fi

CAPTURE_SIZE=$(du -h "$CAPTURE_FILE" | cut -f1)
log_json "INFO" "Uploading frame capture (${CAPTURE_SIZE}) to ${S3_PREFIX}/cadu/"
aws s3 cp "$CAPTURE_FILE" "${S3_PREFIX}/cadu/combined.cadu" \
    --sse aws:kms --sse-kms-key-id "$KMS_KEY_ID"

# Only now (after a successful frame upload) mark the segment uploaded, so the
# listener never reuses this contact id (R6.6).
touch "${SEGMENT_DIR}/.uploaded"

log_json "INFO" "Receiver handoff complete for contact=${CONTACT_ID} (RT-STPS + CSPP run in the shared aggregation job)"
