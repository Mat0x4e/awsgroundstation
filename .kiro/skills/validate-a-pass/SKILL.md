---
name: validate-a-pass
description: Verify a satellite contact actually produced imagery, and reprocess one if needed. Use when checking a pass outcome, re-running a contact through the pipeline, or confirming a Batch render succeeded. Enforces "verify by product evidence, not by exit code" and the correct re-run inputs.
---

# Validate (or reprocess) a pass

The cardinal rule: a green Step Functions execution or a Batch job that exits 0 is NOT proof
imagery exists. `StartVisualization` catches to success on purpose so a render failure does not
fail the run. ALWAYS verify against the products prefix and the metric, never the status.

## Verify a pass produced products

```
BUCKET=groundstation-noaa20-sdr-output-471112743408
aws s3 ls "s3://$BUCKET/products/<YYYY/MM/DD>/<contact_id>/" --recursive
```
Expect composites (True Color, Thermal IR, Day Microphysics) each as PNG + GeoTIFF + JSON.
The NASA branch (NASA-SDR/, render_entrypoint.sh nasa) writes, as PNG + JSON (+ GeoTIFF when enabled):
`viirs_nasa_false_color_<contact>` (I1/I2/I3 false colour), `viirs_nasa_true_color_<contact>` (the REAL true colour,
M5/M4/M3 750 m, solar-zenith normalised, fixed stretch) and `viirs_nasa_thermal_<contact>`. A pass that is all night
has no false_color / true_color on purpose (skipped, not failed: the render log says "skipped"; verify_pass.py
reports it as WARN, never FAIL). A daylight pass that lacks one is a failed product: the job exits 1 and the stale
file moves to `superseded/`. Older runs may hold a `viirs_nasa_true_color_*` that is really the I1/I2/I3 false
colour: judge it by the sidecar `mode` ("True colour (M5/M4/M3)" = real; "True Color" = old false colour).
The true colour is cut where the sun is below ~5 deg (SZA > 85); high-SZA areas stay hazier (no Rayleigh).
An empty prefix = visualization failed, even if the execution says SUCCEEDED.

Completion evidence to confirm (not exit code):
- `ProductsWritten` metric emitted with a NON-ZERO value, AFTER the upload (it is emitted from
  the render/aggregation job post-sync, not at Lambda dispatch -- a dispatch-time read is always 0).
  Read it with the dimension `ContactId` (namespace `SDRPipeline`):
  `aws cloudwatch get-metric-statistics --namespace SDRPipeline --metric-name ProductsWritten --dimensions Name=ContactId,Value=<contact> --statistics Sum --period 3600 --start-time <t0> --end-time <t1>`.
  Reads, `list-metrics` and alarms use `Name=,Value=`; `put-metric-data` writes `--dimensions ContactId=<contact>`
  (`Name=ContactId,Value=<contact>` there stores two wrong dimensions, `Name` and `Value`).
  Datapoints before 2026-12-22 (also `VisualizationFailed`, and `OptDriftDetected` on `InstanceId`) were written
  that wrong way and return nothing for the query above. Find them with
  `aws cloudwatch list-metrics --namespace SDRPipeline --metric-name ProductsWritten`: the series has dimensions
  `Name=ContactId` and `Value=<contact>`. Query it with both:
  `--dimensions Name=Name,Value=ContactId Name=Value,Value=<contact>`.
- The render job log shows `render_entrypoint.sh complete`.
- Fresh object timestamps under `products/<date>/<contact>/`.
- Render logs: log group `/aws/batch/groundstation-noaa20-render`.

The repo tool `scripts/verify_pass.py` automates this ("S3 is truth, metric is corroboration"):
```
python scripts/verify_pass.py <contact_id> --date <YYYY/MM/DD>
```

## Optional geometry checks (local SDR files)
Products existing does not prove they are well placed or clean. With the SDR HDF5 downloaded locally,
add two warn-only checks (never change the overall verdict; code in `scripts/verify_geometry.py`):
```
python scripts/verify_pass.py <contact_id> --date <YYYY/MM/DD> --sdr-dir <dir with GMTCO_*.h5 + SVM15_*.h5>
python scripts/verify_geometry.py <dir>        # geometry checks only, no AWS needed
```
- GEO nadir vs SCPosition: for each scan, the onboard `SCPosition` (ECEF, GMTCO) sub-satellite point
  must match the centre column of the GMTCO Latitude/Longitude grid. WARN if the max offset > 10 km
  (a displaced geolocation grid, as in the contact #10 investigation). Needs no TLE or time conversion.
- M15 fill leak: after masking every uint16 code >= 65528 (not just 65535), the fraction of M15
  brightness temperature > 305 K must be ~0 (WARN above 0.01 %). Unmasked fill codes 65533/65534
  calibrate to ~381 K and show up as hot stripes or gaps in Thermal IR.
- Why these two checks, the measured numbers, and why a coastline overlay is never geolocation
  evidence: `.kiro/skills/viirs-processing/SKILL.md` (entries "Geolocation" and "uint16 Fill Codes").
  This skill owns the procedure; that skill owns the reasoning.

## Reprocess a contact end-to-end

1. Clear the idempotence marker. The key has NO date segment (it is `contacts/<contact_id>/.processing`,
   matching step_functions.tf) -- do NOT add the date, or the re-run short-circuits to AlreadyProcessing:
   ```
   aws s3 rm "s3://$BUCKET/contacts/<contact_id>/.processing"
   ```
2. Start a new execution. `contact_time` is REQUIRED (the state machine derives `contact_date`
   from it); there is no `contact_date` input field:
   ```
   aws stepfunctions start-execution \
     --state-machine-arn arn:aws:states:eu-central-1:471112743408:stateMachine:groundstation-noaa20-sdr-pipeline \
     --input '{"contact_id":"<id>","bucket":"aws-groundstation-demo-reception-471112743408","satellite_id":"33f035e1-73f7-47a5-9df8-fbc48636dca8","contact_time":"2026-10-17T20:33:15Z"}'
   ```
3. Monitor the Batch stages (not CodeBuild): queues `...-fanout-queue` / `...-agg-queue`,
   log groups `/aws/batch/groundstation-noaa20-{fanout,aggregation,render}`.

## Re-render only (inputs already in S3)

If `satdump/` composites and `sdr/` HDF5 already exist for the contact, you can validate just
the render path without re-running fan-out/aggregation:
- satdump branch: invoke the `groundstation-noaa20-viirs-orchestrator` Lambda with
  `{bucket, key: contacts/<date>/<id>/manifest.json}` (it detects satdump and submits a render job).
- nasa branch: submit the render Batch job directly (satdump wins `_detect_path` when both inputs
  exist), passing `RENDER_BRANCH=nasa` plus INPUT_BUCKET/INPUT_PREFIX/CONTACT_ID/CONTACT_DATE/
  KMS_KEY_ID/ENABLE_GEOTIFF/ENABLE_DESTRIPE via `--container-overrides`.
Then re-verify products as above.
