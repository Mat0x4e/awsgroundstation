#!/bin/bash
# p2g_render.sh -- Polar2Grid night/thermal render for AWS Batch (side-by-side trial).
#
# Shaped to drop into render_entrypoint.sh later as a third RENDER_BRANCH ("p2g"):
# same input/output env contract as the nasa branch, wider band include list.
# NOT wired into the state machine or the visualization Lambda.
#
# GPL RULE (polar2grid and satpy are GPL-3.0): they are invoked ONLY as a
# separate command (the "polar2grid" CLI below), never imported into our Python.
# The image stays in the private ECR of this account. See docker/polar2grid/Dockerfile.
#
# Required env vars (same as the nasa branch):
#   INPUT_BUCKET     bucket holding the SDR/GEO files (and where products-p2g/ is written)
#   INPUT_PREFIX     contacts/{CONTACT_DATE}/{CONTACT_ID}
#   CONTACT_ID       Ground Station contact UUID
#   CONTACT_DATE     YYYY/MM/DD
#   KMS_KEY_ID       CMK ARN or key ID for SSE-KMS uploads
#   ENABLE_GEOTIFF   "true" or "false" (false: only PNGs are uploaded)
# Optional:
#   P2G_PRODUCTS     space-separated Polar2Grid product ids
#                    (default: night_microphysics night_fog adaptive_dnb m15 i05)
#   P2G_OUTPUT_BUCKET  output bucket (default: INPUT_BUCKET, the sync bucket
#                    groundstation-noaa20-sync-output-471112743408)
#   RENDER_IN_DIR / RENDER_OUT_DIR / RENDER_STATE_DIR  (test overrides, same as render_entrypoint.sh)
#
# Output: s3://<bucket>/products-p2g/<CONTACT_DATE>/<CONTACT_ID>/ -- NEVER products/.
#
# Fails loudly: Polar2Grid exits 0 with "No product files produced" when inputs
# are missing, and a killed run leaves 0-byte .tif files. So success is decided
# by the files on disk (non-empty, one per requested product), never by the exit code.
#   exit 1  missing required env var
#   exit 3  Polar2Grid produced no file (whatever its exit code)
#   exit 4  some requested product has no non-empty file (finished ones are still uploaded)
#   exit N  Polar2Grid / gdal_translate / upload failed with code N

set -euo pipefail

: "${INPUT_BUCKET:?INPUT_BUCKET is required}"
: "${INPUT_PREFIX:?INPUT_PREFIX is required}"
: "${CONTACT_ID:?CONTACT_ID is required}"
: "${CONTACT_DATE:?CONTACT_DATE is required}"
: "${KMS_KEY_ID:?KMS_KEY_ID is required}"
: "${ENABLE_GEOTIFF:?ENABLE_GEOTIFF is required}"

P2G_PRODUCTS="${P2G_PRODUCTS:-night_microphysics night_fog adaptive_dnb m15 i05}"
OUTPUT_BUCKET="${P2G_OUTPUT_BUCKET:-${INPUT_BUCKET}}"
IN_DIR="${RENDER_IN_DIR:-/tmp/input}"
OUT_DIR="${RENDER_OUT_DIR:-/tmp/output}"
STATE_DIR="${RENDER_STATE_DIR:-/tmp}"
DEST="s3://${OUTPUT_BUCKET}/products-p2g/${CONTACT_DATE}/${CONTACT_ID}/"

ts_log() {
    printf '[%s] [%s] %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$1" "$2"
}

on_exit() {
    local rc=$?
    set +e
    if [ "$rc" -ne 0 ]; then
        ts_log "ERROR" "p2g_render.sh exiting with code ${rc} -- emitting VisualizationFailed metric"
        aws cloudwatch put-metric-data --namespace SDRPipeline \
            --metric-name VisualizationFailed --unit Count --value 1 \
            --dimensions "Name=ContactId,Value=${CONTACT_ID}" || true
    fi
    return "$rc"
}
trap on_exit EXIT

# Widened band list vs the nasa branch (adds SVM07/11/12/16, SVDNB, GDNBO).
# Both terrain-corrected (GMTCO/GITCO) and ellipsoid (GMODO/GIGTO) geolocation.
SDR_INCLUDES=(
    "SVI05*.h5"
    "SVM07*.h5" "SVM11*.h5" "SVM12*.h5" "SVM15*.h5" "SVM16*.h5"
    "SVOM15*.h5"
    "SVDNB*.h5"
    "GDNBO*.h5"
    "GMTCO*.h5" "GITCO*.h5"
    "GMODO*.h5" "GIGTO*.h5"
)

mkdir -p "${IN_DIR}/sdr" "${OUT_DIR}" "${STATE_DIR}/p2g_work"
WORK_DIR="${STATE_DIR}/p2g_work"
rm -f "${WORK_DIR}"/*.tif 2>/dev/null || true

ts_log "INFO" "=== p2g pre_build: syncing SDR/GEO from s3://${INPUT_BUCKET}/${INPUT_PREFIX}/sdr/ ==="
SYNC_ARGS=(--exclude "*")
for inc in "${SDR_INCLUDES[@]}"; do SYNC_ARGS+=(--include "$inc"); done
aws s3 sync "s3://${INPUT_BUCKET}/${INPUT_PREFIX}/sdr/" "${IN_DIR}/sdr/" "${SYNC_ARGS[@]}"

SDR_COUNT=$(find "${IN_DIR}/sdr" -maxdepth 1 -name '*.h5' | wc -l | tr -d ' ')
ts_log "INFO" "Downloaded ${SDR_COUNT} HDF5 file(s) to ${IN_DIR}/sdr/"

# FULL pass: polar2grid groups all granules itself (no granule limit here).
# Polar2Grid writes into the current directory, so run it from the work dir.
ts_log "INFO" "=== p2g build: polar2grid -r viirs_sdr -w geotiff -p ${P2G_PRODUCTS} ==="
P2G_RC=0
# shellcheck disable=SC2086  # P2G_PRODUCTS is intentionally word-split
( cd "${WORK_DIR}" && polar2grid -r viirs_sdr -w geotiff -p ${P2G_PRODUCTS} -f "${IN_DIR}/sdr" ) || P2G_RC=$?
if [ "$P2G_RC" -ne 0 ]; then
    ts_log "ERROR" "polar2grid exited with code ${P2G_RC}"
fi

# A killed run leaves 0-byte .tif files: drop them so they are never counted or uploaded.
find "${WORK_DIR}" -name '*.tif' -type f -empty -delete 2>/dev/null || true

if [ -z "$(find "${WORK_DIR}" -name '*.tif' -type f -size +0c 2>/dev/null | head -n 1)" ]; then
    ts_log "ERROR" "polar2grid produced NO product file (rc=${P2G_RC}); failing loudly"
    exit "$([ "$P2G_RC" -ne 0 ] && echo "$P2G_RC" || echo 3)"
fi

# Per requested product: a non-empty file whose name contains _<product>_.
MISSING=()
for p in ${P2G_PRODUCTS}; do
    if [ -z "$(find "${WORK_DIR}" -name "*_${p}_*.tif" -type f -size +0c 2>/dev/null | head -n 1)" ]; then
        MISSING+=("$p")
        ts_log "ERROR" "requested product has no output file: ${p}"
    fi
done

# GeoTIFF -> PNG (Polar2Grid has no PNG writer); GeoTIFF kept only if ENABLE_GEOTIFF=true.
for tif in "${WORK_DIR}"/*.tif; do
    [ -s "$tif" ] || continue
    base="$(basename "$tif" .tif)"
    gdal_translate -q -of PNG "$tif" "${OUT_DIR}/${base}.png"
    [ -s "${OUT_DIR}/${base}.png" ] || { ts_log "ERROR" "PNG conversion produced no file for ${base}"; exit 5; }
    rm -f "${OUT_DIR}/${base}.png.aux.xml"
    if [ "${ENABLE_GEOTIFF}" = "true" ]; then cp "$tif" "${OUT_DIR}/${base}.tif"; fi
done

ts_log "INFO" "=== p2g post_build: uploading to ${DEST} ==="
aws s3 sync "${OUT_DIR}/" "${DEST}" --sse aws:kms --sse-kms-key-id "${KMS_KEY_ID}"

# ProductsWritten is counted AFTER the upload from files on disk (dispatch-vs-completion).
COUNT=$(find "${OUT_DIR}" -type f -size +0c | wc -l | tr -d ' ')
aws cloudwatch put-metric-data --namespace SDRPipeline --metric-name ProductsWritten \
    --unit Count --value "${COUNT}" --dimensions "Name=ContactId,Value=${CONTACT_ID}" \
    || echo "WARNING: ProductsWritten metric publish failed (non-fatal)"
ts_log "INFO" "ProductsWritten metric published: contact_id=${CONTACT_ID} count=${COUNT}"

if [ "$P2G_RC" -ne 0 ]; then exit "$P2G_RC"; fi
if [ "${#MISSING[@]}" -gt 0 ]; then
    ts_log "ERROR" "p2g_render.sh incomplete, missing: ${MISSING[*]}"
    exit 4
fi
ts_log "INFO" "p2g_render.sh complete: contact=${CONTACT_ID}"
