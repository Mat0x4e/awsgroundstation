# Operator Runbook

Standing rules and checks for whoever operates the pipeline. How to book and process a pass is in
the [README](../README.md) ("Booking a pass", "Processing a pass"); how to fly a first sync contact
is the checklist in [`SYNC_PIPELINE.md`](SYNC_PIPELINE.md#first-sync-contact---checklist).

> Rewritten 2026-11-19. The earlier "post-refinement follow-ups" (apply the refinement Terraform,
> run the compute bake-off, adopt the out-of-band CodeBuild project) are all done or superseded:
> the refinement is applied, ADR-001 is accepted and the Batch migration replaced the bake-off,
> and `satdump-noaa20-processing` was deleted. Their history is in git and in
> [`ARCHITECTURE_REFINEMENT.md`](ARCHITECTURE_REFINEMENT.md).

## Standing operational reminders

- **Post-pass verification:** `python scripts/verify_pass.py <contact_id> --date YYYY/MM/DD --save-report output/contact-NN_<station>_<date>` checks products, metrics and alarms in one go and exits non-zero if the pass produced no imagery. Reports land in the contact output folder (naming and layout: [`OUTPUT_LAYOUT.md`](OUTPUT_LAYOUT.md)). Example (contact #7): `python scripts/verify_pass.py dcef1518-c454-401f-bdcd-dc2e73fe89a5 --date 2026/10/17 --save-report output/contact-07_oregon-1_2026-10-17`. It covers the async path only; a sync pass is verified by hand for now.
- **Verify products, not execution status.** A `SUCCEEDED` run does not prove imagery. Failures surface via SNS: `ProductsWritten==0`, `VisualizationFailed`, `ChunksFailed` / all-chunks-failed, async `ExecutionsFailed`, and the sync `ReceiverReadyFailure` and `OptDriftDetected` alarms. Make sure the SNS topic has a **confirmed** subscription, or the alarms fire into the void.
- **Scheduler cron stays DISABLED.** Booking is a deliberate manual act (~$105-130 per contact). The monthly budget (`security/budget.tf`, default $500, account-wide, SNS at 80%/100%/forecast) is the backstop against an accidental re-enable.
- **Book new async contacts on the Terraform-managed profile** (`terraform -chdir=infra output mission_profile_arn`, `32a1fdbb-...`). The older unmanaged `2655b0f6-...` profile still exists (contacts #1-#6); see [`WORKSTREAMS.md`](WORKSTREAMS.md).
- **Terraform apply** is run by the orchestrating session only after the user agrees to the plan; subagents are plan-only ([`.kiro/steering/delegation-and-safety.md`](../.kiro/steering/delegation-and-safety.md)). `terraform plan` should show "No changes" between deliberate changes.
- **Sync path is not flight-ready** until the packet-format gate is cleared - follow the [first sync contact checklist](SYNC_PIPELINE.md#first-sync-contact---checklist).
- **`/opt/*` drift is detected, not reconstructed.** If `OptDriftDetected` fires, `/opt/rt-stps` or `/opt/SDR_4_1` is missing or empty on an instance: restore it by hand before the next pass (`ssm_drift_check.tf`, OE-2 in the refinement doc).
- **Images bake the code.** Batch jobs run code built into the ECR images: after changing `scripts/`, rebuild the image from the right branch before validating (`.kiro/skills/rebuild-image-from-branch`).
- **LUT cache.** A weekly CodeBuild job (`sdr_pipeline/lut_cache.tf`) refreshes the CSPP LUTs in S3; a cold cache falls back to `sdr_luts.sh` automatically.
- **NOAA-20 HRD horizon.** The S-NPP data cessation (2026-11-02) does not affect NOAA-20, but it is a precedent. Find NOAA-20's own HRD Direct Broadcast sunset date (JPSS / NOAA OSPO) and record it in [`CONTACTS.md`](CONTACTS.md): it bounds the useful life of the DigIF pipeline.

## Operator workstation: MCP TLS behind the corporate proxy

The MCP servers run under Python/`uvx`, which uses `certifi`'s CA store and does not trust the
corporate TLS-interception root CA (`CERTIFICATE_VERIFY_FAILED`). The fix is in
`C:\Users\mbonnet\.kiro\settings\mcp.json`: the `fetch`, `aws-docs` and `aws-mcp` servers set
`SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` to `C:/Users/mbonnet/.kiro/certs/corporate-ca-bundle.pem`.
Regenerate the PEM if the corporate CA rotates (export `Cert:\LocalMachine\Root` + `CA` to one PEM).
`search_documentation` lives on the `aws-docs` server, not the `aws-mcp` proxy.

## Where the design decisions live

| Artifact | Path |
|---|---|
| Target design, delta backlog, ADR-001/002 | [`ARCHITECTURE_REFINEMENT.md`](ARCHITECTURE_REFINEMENT.md) |
| Accepted trade-offs | [`ARCHITECTURE.md`](ARCHITECTURE.md) -> "Accepted architectural tradeoffs" |
| Batch migration | [`CLEAN_COMPUTE_PIPELINE_MIGRATION.md`](CLEAN_COMPUTE_PIPELINE_MIGRATION.md), [`CLEAN_COMPUTE_PIPELINE_HANDOFF.md`](CLEAN_COMPUTE_PIPELINE_HANDOFF.md) |
| Reviews and investigations | [`reviews/`](reviews/) |
| Quality-gate workflow | [`.kiro/steering/wa-delta-workflow.md`](../.kiro/steering/wa-delta-workflow.md) |

## Polar2Grid side-by-side trial

This section covers the one-time steps needed to bring the Polar2Grid trial live. All four steps
are sequential and require the owner's attention at the transitions between them. The trial design
and the resolution of the open architecture points are in
[`docs/p2g-side-by-side.md`](p2g-side-by-side.md).

### Step 1: Apply the Terraform plan

The plan is 11 to add, 0 to change, 0 to destroy, all under `module.polar2grid_trial[0]`.
Resources: private ECR repo, ECR lifecycle policy, log group, CodeBuild project
(`groundstation-noaa20-p2g-docker-build`), Batch job definition (`groundstation-noaa20-p2g`),
and three IAM roles (job, execution, CodeBuild service). The plan file is at
`$env:TEMP\p2g.tfplan` (not `.approved`).

Procedure after the owner explicitly agrees to the plan summary above:

1. Rename to the approved form (this is the agreement gate):
   `Rename-Item $env:TEMP\p2g.tfplan $env:TEMP\p2g.approved.tfplan`
2. Apply exactly that file as one unchained command:
   `terraform -chdir=infra apply $env:TEMP\p2g.approved.tfplan`
3. Delete the plan file immediately after the apply attempt, success or failure:
   `Remove-Item $env:TEMP\p2g.approved.tfplan`
4. Verify: re-run `terraform -chdir=infra plan` and confirm "No changes".

Note: existing live infra (branch `impl/sync-receiver-ddx`) is ahead of `main` until the D8 PR
merges. A plain `terraform plan` on `main` would show those D8 resources as additions. The D8 PR
and the p2g PR must not be applied from the same plan file. Apply them separately; check
`docs/WORKSTREAMS.md` to confirm no other apply is in flight.

### Step 2: Image build

The p2g CodeBuild project uses native GitHub source (`source_version = "main"` in Terraform),
which is the same pattern as `groundstation-noaa20-viirs-docker-build`. For native-source projects
`--source-version` IS the correct branch override and `REPO_BRANCH` is ignored. See
`.kiro/skills/rebuild-image-from-branch/SKILL.md` (CORRECTION section).

`docker/polar2grid/Dockerfile` is on branch `feat/p2g-side-by-side` only. It is not on `main`.
Until the PR merges, the build must be pinned to that branch with `--source-version`.

The build also fails if `CMGDEM_SHA256` is empty. Pass the sha256 of `CMGDEM.hdf` as an
environment variable override at build time.

Build command:
```
aws codebuild start-build ^
  --project-name groundstation-noaa20-p2g-docker-build ^
  --source-version feat/p2g-side-by-side ^
  --environment-variables-override name=CMGDEM_SHA256,value=<sha256>,type=PLAINTEXT ^
  --timeout-in-minutes-override 60 ^
  --region eu-central-1
```

Poll to completion:
```
aws codebuild batch-get-builds --region eu-central-1 --ids <build-id> ^
  --query "builds[0].{status:buildStatus,phase:currentPhase}"
```

Confirm the image landed before proceeding (a failed build leaves the old image silently):
```
aws ecr describe-images --repository-name groundstation-noaa20-p2g ^
  --region eu-central-1 --image-ids imageTag=latest ^
  --query "imageDetails[0].imagePushedAt"
```

Do not submit a Batch job until the ECR push time has advanced.

### Step 3: Batch job submit

Contact `b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3` (date `2026/12/18`). Submit once the SDR files
exist under `s3://groundstation-noaa20-sync-output-471112743408/contacts/2026/12/18/b02cfe5a-.../sdr/`.
The job runs on the existing `groundstation-noaa20-agg-queue`. No new queue or compute environment
was added.

Check that SDR files are present before submitting:
```
aws s3 ls s3://groundstation-noaa20-sync-output-471112743408/contacts/2026/12/18/b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3/sdr/ ^
  --region eu-central-1
```

Submit command (INPUT_BUCKET, KMS_KEY_ID and ENABLE_GEOTIFF are set in the job definition
defaults; supply the three per-contact overrides):
```
aws batch submit-job ^
  --region eu-central-1 ^
  --job-name groundstation-noaa20-p2g-b02cfe5a ^
  --job-queue groundstation-noaa20-agg-queue ^
  --job-definition groundstation-noaa20-p2g ^
  --container-overrides "{\"environment\":[
    {\"name\":\"INPUT_PREFIX\",\"value\":\"contacts/2026/12/18/b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3\"},
    {\"name\":\"CONTACT_ID\",\"value\":\"b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3\"},
    {\"name\":\"CONTACT_DATE\",\"value\":\"2026/12/18\"}
  ]}"
```

Verify by evidence (not just exit code -- Polar2Grid exits 0 with no output on missing inputs):

1. Products are present and non-empty:
   ```
   aws s3 ls s3://groundstation-noaa20-sync-output-471112743408/products-p2g/2026/12/18/b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3/ ^
     --region eu-central-1
   ```
   Expected: `.tif` and `.png` files for each of `night_microphysics`, `night_fog`,
   `adaptive_dnb`, `m15`, `i05`; timestamps from this run; no zero-byte files.

2. `ProductsWritten` metric was emitted with a value > 0:
   ```
   aws cloudwatch get-metric-statistics ^
     --namespace SDRPipeline --metric-name ProductsWritten ^
     --dimensions Name=ContactId,Value=b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3 ^
     --start-time 2026-12-18T00:00:00Z --end-time 2026-12-19T00:00:00Z ^
     --period 86400 --statistics Sum --region eu-central-1
   ```

3. `VisualizationFailed` metric was NOT emitted (should be missing or 0).

A job status of SUCCEEDED proves only that the container exited 0. Use the file evidence above.

### Step 4: Side-by-side report

After the job succeeds, compare the p2g products against the nasa-branch products for the same
contact (under `s3://.../products/2026/12/18/b02cfe5a-.../`).

The comparison covers:
- Night Microphysics (DNB + M12 + M15) -- not produced by the nasa branch; this is a new product.
- Night fog -- also not produced by the nasa branch.
- DNB (adaptive_dnb) -- not produced by the nasa branch.
- Thermal (M15 / I5 brightness temperature) -- both branches produce a thermal product; compare
  the geolocation (they should match since both read the same GMTCO/GITCO) and the stretch.
- Format: p2g produces GeoTIFF + PNG (via gdal_translate); the nasa branch produces both too.
- Memory: check the job's `describe-jobs` `memory` field and confirm peak usage stayed well
  under the 30720 MiB job limit. The polar2grid evaluation measured 7+ GB OOM at 7.5 GB (2-band
  sharpened RGB on 8 granules) but all single-band and low-band products finished inside 6 GB.
  The 30720 MiB limit provides a 4x margin for single-band products; a full-pass sharpened RGB
  may still approach it.

Write findings in `docs/p2g-side-by-side.md` under a new "Contact B results" section.
