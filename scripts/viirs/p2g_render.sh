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
#                    (default: night_fog adaptive_dnb m15; night_microphysics and i05 dropped,
#                    see docs/p2g-side-by-side.md section 2.2)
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
#   exit 6  some product is degenerate (a colour channel is constant over its valid pixels);
#           that product is NOT uploaded, the others are
#   exit 8  some product used fewer granules than the SDR set holds (see granule rule below);
#           that product is NOT uploaded, the others are
#   exit N  Polar2Grid / gdal_translate / upload failed with code N
#
# Extra checks (all logged to CloudWatch):
#   - polar2grid runs with -v so its warnings reach the log.
#   - Peak memory after the polar2grid step: cgroup v2 memory.peak (container total, includes
#     page cache) and /usr/bin/time -v max RSS (largest process), whichever exist.
#   - Granule rule: a granule is the key _dYYYYMMDD_tHHMMSSS_ in the file name. SDR_GRANULES =
#     distinct keys over all SV*.h5 files. For each product, USABLE = keys present in EVERY
#     file family the product reads (e.g. night_fog: SVM12+SVM15+SVM16+GMTCO|GMODO). USABLE must
#     equal SDR_GRANULES, else the product silently covers fewer granules: logged, not uploaded,
#     exit 8. Derived from the input files because satpy does not report granules used.
#   - Degenerate rule: a decimated copy (5% per axis) is read; over valid pixels (alpha != 0)
#     every non-alpha channel must have more than one distinct value, else exit 6.

set -euo pipefail

: "${INPUT_BUCKET:?INPUT_BUCKET is required}"
: "${INPUT_PREFIX:?INPUT_PREFIX is required}"
: "${CONTACT_ID:?CONTACT_ID is required}"
: "${CONTACT_DATE:?CONTACT_DATE is required}"
: "${KMS_KEY_ID:?KMS_KEY_ID is required}"
: "${ENABLE_GEOTIFF:?ENABLE_GEOTIFF is required}"

P2G_PRODUCTS="${P2G_PRODUCTS:-night_fog adaptive_dnb m15}"
TIME_BIN="${P2G_TIME_BIN:-/usr/bin/time}"
CGROUP_PEAK_FILE="${P2G_CGROUP_PEAK_FILE:-/sys/fs/cgroup/memory.peak}"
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
        # put-metric-data --dimensions shorthand is Key=Value (not Name=,Value=).
        aws cloudwatch put-metric-data --namespace SDRPipeline \
            --metric-name VisualizationFailed --unit Count --value 1 \
            --dimensions "ContactId=${CONTACT_ID}" || true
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

# Granule key of a file name: _dYYYYMMDD_tHHMMSSS_ (same for an SDR file and its GEO file).
# Pure bash on purpose (no forks per file): FAM_SET["<family>|<key>"] for every downloaded file,
# ALL_SET[<key>] for every key seen on an SV* (SDR) file.
declare -A FAM_SET=()
declare -A ALL_SET=()
KEY_RE='(_d[0-9]{8}_t[0-9]{7}_)'
for f in "${IN_DIR}/sdr"/*.h5; do
    [ -e "$f" ] || continue
    name="${f##*/}"
    [[ "$name" =~ $KEY_RE ]] || continue
    fam="${name%%_*}"
    FAM_SET["${fam}|${BASH_REMATCH[1]}"]=1
    case "$fam" in SV*) ALL_SET["${BASH_REMATCH[1]}"]=1 ;; esac
done
SDR_GRANULES="${#ALL_SET[@]}"
ts_log "INFO" "SDR granules in input set: ${SDR_GRANULES}"

# File families each product reads (space-separated; | = alternatives). "" = unknown product.
product_families() {
    case "$1" in
        m15) echo "SVM15 GMTCO|GMODO" ;;
        i05) echo "SVI05 GITCO|GIGTO" ;;
        night_fog) echo "SVM12 SVM15 SVM16 GMTCO|GMODO" ;;
        adaptive_dnb|hncc_dnb|dynamic_dnb|histogram_dnb) echo "SVDNB GDNBO" ;;
        *) echo "" ;;
    esac
}

# Prints the number of granules for which every family of product $1 is present (-1 = unknown).
usable_granules() {
    local fams fam alt key n=0 ok found
    fams="$(product_families "$1")"
    if [ -z "$fams" ]; then echo "-1"; return; fi
    for key in "${!ALL_SET[@]}"; do
        ok=1
        for fam in $fams; do
            found=0
            for alt in ${fam//|/ }; do
                if [ -n "${FAM_SET["${alt}|${key}"]:-}" ]; then found=1; fi
            done
            if [ "$found" = 0 ]; then ok=0; fi
        done
        if [ "$ok" = 1 ]; then n=$((n + 1)); fi
    done
    echo "$n"
}
# Returns 0 (degenerate) when some non-alpha channel has <= 1 distinct value over valid pixels.
# Details go to stderr. Reads 5% decimated XYZ dumps, never the full array.
# The GDAL XYZ driver writes ONLY the first band of a multi-band dataset ("Warning 6: XYZ driver
# only uses the first band"), so every band is dumped on its own (-b N); the dumps have the same
# pixel order and are joined by line number. Reading one multi-band dump made every RGB product
# look constant on channels 2 and 3 (contact #11 night_fog false positive).
is_degenerate() {
    local tif="$1" alpha nb rc b files=()
    read -r alpha nb < <(gdalinfo "$tif" | awk '/^Band [0-9]+/ { n++; if ($0 ~ /ColorInterp=Alpha/) a=$2 } END { print a+0, n+0 }')
    if [ "$nb" -lt 1 ]; then return 0; fi
    for ((b = 1; b <= nb; b++)); do
        gdal_translate -q -of XYZ -b "$b" -outsize 5% 5% "$tif" "${STATE_DIR}/p2g_decimated.${b}.xyz" || { rm -f "${STATE_DIR}"/p2g_decimated.*.xyz; return 0; }
        files+=("${STATE_DIR}/p2g_decimated.${b}.xyz")
    done
    rc=0
    awk -v nb="$nb" -v alpha="$alpha" '
        FNR == 1 { fi++ }
        { v[fi, FNR] = $3; if (FNR > rows) rows = FNR }
        END { for (r = 1; r <= rows; r++) {
                  if (alpha > 0 && v[alpha, r] == 0) continue
                  valid++
                  for (b = 1; b <= nb; b++) { if (b == alpha) continue
                      if (!((b SUBSEP v[b, r]) in seen)) { seen[b, v[b, r]] = 1; distinct[b]++ } } }
              bad = (valid == 0)
              for (b = 1; b <= nb; b++) { if (b == alpha) continue
                  printf "channel %d: %d distinct value(s)\n", b, distinct[b] > "/dev/stderr"
                  if (distinct[b] <= 1) bad = 1 }
              printf "valid decimated pixels: %d\n", valid > "/dev/stderr"
              exit(bad ? 0 : 1) }' "${files[@]}" || rc=$?
    rm -f "${files[@]}"
    return "$rc"
}

# FULL pass: polar2grid groups all granules itself (no granule limit here).
# Polar2Grid writes into the current directory, so run it from the work dir.
ts_log "INFO" "=== p2g build: polar2grid -v -r viirs_sdr -w geotiff -p ${P2G_PRODUCTS} ==="
P2G_RC=0
# shellcheck disable=SC2086  # P2G_PRODUCTS is intentionally word-split
TIME_OUT="${STATE_DIR}/p2g_time.txt"
rm -f "${TIME_OUT}"
TIME_CMD=()
if [ -x "${TIME_BIN}" ]; then TIME_CMD=("${TIME_BIN}" -v -o "${TIME_OUT}"); fi
( cd "${WORK_DIR}" && ${TIME_CMD[@]+"${TIME_CMD[@]}"} polar2grid -v -r viirs_sdr -w geotiff -p ${P2G_PRODUCTS} -f "${IN_DIR}/sdr" ) || P2G_RC=$?
if [ "$P2G_RC" -ne 0 ]; then
    ts_log "ERROR" "polar2grid exited with code ${P2G_RC}"
fi

# Peak memory (both sources are logged when present; see header).
if [ -r "${CGROUP_PEAK_FILE}" ]; then
    PEAK_B="$(tr -d '[:space:]' < "${CGROUP_PEAK_FILE}")"
    ts_log "INFO" "peak memory (cgroup memory.peak, container total incl. page cache): $((PEAK_B / 1048576)) MiB"
else
    ts_log "INFO" "peak memory (cgroup memory.peak): not available (${CGROUP_PEAK_FILE})"
fi
if [ -s "${TIME_OUT}" ]; then
    RSS_KB="$(awk -F': ' '/Maximum resident set size/ {print $2}' "${TIME_OUT}")"
    ts_log "INFO" "peak memory (max RSS of largest process, /usr/bin/time -v): $((RSS_KB / 1024)) MiB"
else
    ts_log "INFO" "peak memory (/usr/bin/time -v max RSS): not available (${TIME_BIN})"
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

# Per product quality gates: granule count, then degenerate channels. A failing product is
# never converted or uploaded; the others are.
REJECTED=" "
DEGENERATE=()
GRANULE_BAD=()
for p in ${P2G_PRODUCTS}; do
    if [ "$SDR_GRANULES" -gt 0 ]; then
        U="$(usable_granules "$p")"
        if [ "$U" -lt 0 ]; then
            ts_log "WARN" "granule check skipped for ${p}: unknown file families"
        elif [ "$U" -ne "$SDR_GRANULES" ]; then
            ts_log "ERROR" "granule mismatch for ${p}: ${U} usable of ${SDR_GRANULES} SDR granules"
            GRANULE_BAD+=("$p"); REJECTED+="${p} "
            continue
        else
            ts_log "INFO" "granule check ok for ${p}: ${U} of ${SDR_GRANULES}"
        fi
    fi
    for tif in "${WORK_DIR}"/*_${p}_*.tif; do
        [ -s "$tif" ] || continue
        DEGEN_RC=0
        is_degenerate "$tif" 2> "${STATE_DIR}/p2g_degen.txt" || DEGEN_RC=$?
        DETAIL="$(tr '\n' ';' < "${STATE_DIR}/p2g_degen.txt")"
        if [ "$DEGEN_RC" -eq 0 ]; then
            ts_log "ERROR" "degenerate product ${p} ($(basename "$tif")): ${DETAIL}"
            DEGENERATE+=("$p"); REJECTED+="${p} "
            break
        fi
        ts_log "INFO" "variation check ok for ${p}: ${DETAIL}"
    done
done

# GeoTIFF -> PNG (Polar2Grid has no PNG writer); GeoTIFF kept only if ENABLE_GEOTIFF=true.
for tif in "${WORK_DIR}"/*.tif; do
    [ -s "$tif" ] || continue
    base="$(basename "$tif" .tif)"
    skip=0
    for p in ${REJECTED}; do
        case "$base" in *_${p}_*) skip=1 ;; esac
    done
    if [ "$skip" = 1 ]; then continue; fi
    gdal_translate -q -of PNG "$tif" "${OUT_DIR}/${base}.png"
    [ -s "${OUT_DIR}/${base}.png" ] || { ts_log "ERROR" "PNG conversion produced no file for ${base}"; exit 5; }
    rm -f "${OUT_DIR}/${base}.png.aux.xml"
    if [ "${ENABLE_GEOTIFF}" = "true" ]; then cp "$tif" "${OUT_DIR}/${base}.tif"; fi
done

ts_log "INFO" "=== p2g post_build: uploading to ${DEST} ==="
aws s3 sync "${OUT_DIR}/" "${DEST}" --sse aws:kms --sse-kms-key-id "${KMS_KEY_ID}"

# ProductsWritten is counted AFTER the upload from files on disk (dispatch-vs-completion).
COUNT=$(find "${OUT_DIR}" -type f -size +0c | wc -l | tr -d ' ')
# put-metric-data --dimensions shorthand is Key=Value (not Name=,Value=).
aws cloudwatch put-metric-data --namespace SDRPipeline --metric-name ProductsWritten \
    --unit Count --value "${COUNT}" --dimensions "ContactId=${CONTACT_ID}" \
    || echo "WARNING: ProductsWritten metric publish failed (non-fatal)"
ts_log "INFO" "ProductsWritten metric published: contact_id=${CONTACT_ID} count=${COUNT}"

if [ "$P2G_RC" -ne 0 ]; then exit "$P2G_RC"; fi
if [ "${#MISSING[@]}" -gt 0 ]; then
    ts_log "ERROR" "p2g_render.sh incomplete, missing: ${MISSING[*]}"
    exit 4
fi
if [ "${#DEGENERATE[@]}" -gt 0 ]; then
    ts_log "ERROR" "p2g_render.sh degenerate products not uploaded: ${DEGENERATE[*]}"
    exit 6
fi
if [ "${#GRANULE_BAD[@]}" -gt 0 ]; then
    ts_log "ERROR" "p2g_render.sh granule mismatch, products not uploaded: ${GRANULE_BAD[*]}"
    exit 8
fi
ts_log "INFO" "p2g_render.sh complete: contact=${CONTACT_ID}"
