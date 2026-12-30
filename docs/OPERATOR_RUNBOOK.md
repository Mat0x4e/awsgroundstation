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
- **Images bake the code.** Batch jobs run code built into the ECR images: after changing `scripts/`, rebuild the image from the right branch before validating (`.kiro/skills/rebuild-image-from-branch`). Details in "Image rebuild reminders" below.
- **LUT cache.** A weekly CodeBuild job (`sdr_pipeline/lut_cache.tf`) refreshes the CSPP LUTs in S3; a cold cache falls back to `sdr_luts.sh` automatically.
- **NOAA-20 HRD horizon.** The S-NPP data cessation (2026-11-02) does not affect NOAA-20, but it is a precedent. Find NOAA-20's own HRD Direct Broadcast sunset date (JPSS / NOAA OSPO) and record it in [`CONTACTS.md`](CONTACTS.md): it bounds the useful life of the DigIF pipeline.

## Image rebuild reminders

A merge does not change what runs. Render and aggregation jobs run the code baked into the ECR
images, so anything that lives in an image needs a rebuild after the change merges.

| Changed | Rebuild | Ref |
|---|---|---|
| `scripts/viirs/render_entrypoint.sh`, `docker/viirs-visualization/`, anything else the render job runs | CodeBuild `groundstation-noaa20-viirs-docker-build` -> ECR `groundstation-noaa20-viirs-visualization` | `--source-version <branch or main>` (native GitHub source) |
| `docker/polar2grid/`, `scripts/viirs/p2g_render.sh` | CodeBuild `groundstation-noaa20-p2g-docker-build` (needs the `CMGDEM_SHA256` override, see the Polar2Grid section) -> ECR `groundstation-noaa20-p2g` | `--source-version <branch or main>` |
| SDR aggregation image (SatDump, RT-STPS, CSPP, aggregation scripts) | CodeBuild `groundstation-noaa20-sdr-docker-build` -> `...-sdr-pipeline` | `REPO_BRANCH` variable override. `--source-version` is ignored here. Timeout 30 min: pass a longer one for the ~22 GB image |

- After a change is merged, rebuild from `main`. Before validating a feature branch, rebuild from that branch, then rebuild from `main` once it merges.
- Confirm the push by evidence: `aws ecr describe-images --repository-name <repo> --image-ids imageTag=latest --query "imageDetails[0].imagePushedAt"` must be newer than the merge. A failed build leaves the old image in place silently.
- Terraform changes to a Lambda or an SSM document apply through Terraform, not through an image build. A change that touches both (the 2026-12-22 metric dimension fix did) needs both.

## Alarm inventory

All alarms notify the same SNS topic. Names below are the live names (checked with `describe-alarms`
on 2026-12-22, all `OK`). `project` = `groundstation-noaa20`. Alarms in `observability` also carry
the environment (`-demo-`). Every alarm uses `treat_missing_data = notBreaching`, so a missing
datapoint never fires: an alarm can sit `OK` forever with a wrong dimension set. Test each data path
once after any change to a publisher or a dimension (see "Testing a data path" below).

**Custom metrics published by the pipeline**

| Alarm | Namespace / metric | Dimensions | Fires when | Detection delay | Known blind spots |
|---|---|---|---|---|---|
| `project-viirs-products-written-zero` | `SDRPipeline` / `ProductsWritten` | Metrics Insights `MIN` over `SCHEMA(SDRPipeline, ContactId)` | any `ContactId` series is `<= 0` in the period | up to ~5 min (period 300) | A render that dies before publishing raises nothing (missing data). A Polar2Grid trial that writes 0 also fires. MIN keeps a trial success from hiding a production zero. **OK action** fires on ALARM→OK. |
| `project-viirs-render-failed` | `SDRPipeline` / `VisualizationFailed` (render-job EXIT trap) | `MAX` over `SCHEMA(SDRPipeline, ContactId)` | any series `> 0` in the period | up to ~5 min (period 300) | Only trapped non-zero exits. A SIGKILL or OOM kill publishes nothing. **OK action** fires on ALARM→OK. |
| `project-sdr-granules-failed` | `SDRPipeline` / `SdrGranulesFailed` | `MAX` over `SCHEMA(SDRPipeline, ContactId)` | any series `> 0` in the hour | up to ~60 min | No datapoint if aggregation dies before it publishes (missing data is not a breach) |
| `project-sdr-chunks-all-failed` | `SDRPipeline` / `ChunksFailed`, `ChunksSucceeded` (Step Functions log-filter metrics) | none; math `IF(m1 > 0 AND m2 == 0, 1, 0)` | every chunk of a fan-out failed | up to ~60 min (period 3600) | Partial chunk failures do not fire (by design, see `sdr-granules-failed`) |
| `project-sdr-visualization-failed` | `SDRPipeline` / `VisualizationFailed` (log-filter on state `NotifyVisualizationFailed`) | none | the SFN visualization catch path ran, `Sum > 0` | ~5 min | Does not see the render-job `VisualizationFailed` series (that has a `ContactId` dimension); `viirs-render-failed` covers it |
| `project-sync-visualization-failed` | `SyncPipeline` / `VisualizationFailed` (log-filter) | none | the sync visualization catch path ran | ~5 min | Same as above, for the sync state machine |
| `project-aggregation-opt-drift` | `SDRPipeline` / `OptDriftDetected` | `InstanceId` = aggregation instance | `/opt/rt-stps` or `/opt/SDR_4_1` missing or empty, `Maximum > 0` | up to 24 h (period 86400) | A stopped instance runs no check, so no data and no alarm. **OK action** fires on ALARM→OK. |
| `project-sync-receiver-opt-drift` | `SyncPipeline` / `OptDriftDetected` | `InstanceId` = receiver | receiver files, units or DDX stream differ from the provisioned state | up to 24 h | Same as above. **OK action** fires on ALARM→OK. |
| `project-sync-receiver-ready-failure` | `SyncPipeline` / `ReceiverReadyFailure` | `InstanceId` = receiver | PREPASS readiness verify failed | ~5 min | No PREPASS, no datapoint. A readiness check that never runs raises nothing |
| `project-sync-ddx-ready-failure` | `SyncPipeline` / `DdxReadyFailure` | `InstanceId` = receiver | DDX not ready in PREPASS | ~5 min | Same as above |
| `project-sync-listener-ready-failure` | `SyncPipeline` / `ListenerReadyFailure` | `InstanceId` = receiver | listener not ready in PREPASS | ~5 min | Same as above |

**AWS-published metrics** (no publisher of ours, so no dimension-shorthand risk)

| Alarm | Namespace / metric | Dimensions | Fires when | Detection delay |
|---|---|---|---|---|
| `project-demo-contact-failed` | `AWS/GroundStation` / `ContactStatus` | `Status=FAILED` | `Sum > 0` | ~5 min |
| `project-demo-contact-failed-to-schedule` | `AWS/GroundStation` / `ContactStatus` | `Status=FAILED_TO_SCHEDULE` | `Sum > 0` | ~5 min |
| `project-demo-s3-errors` | `AWS/S3` / `4xxErrors` | `BucketName` = reception bucket, `FilterId=AllMetrics` | `Sum > 10` | ~5 min |
| `project-sdr-pipeline-execution-failures` | `AWS/States` / `ExecutionsFailed` | `StateMachineArn` = SDR pipeline | `Sum > 0` | ~1 min |
| `project-sync-pipeline-execution-failures` | `AWS/States` / `ExecutionsFailed` | `StateMachineArn` = sync pipeline | `Sum > 0` | ~1 min |
| `project-sync-pipeline-execution-timeouts` | `AWS/States` / `ExecutionsTimedOut` | `StateMachineArn` = sync pipeline | `Sum > 0` | ~1 min |
| `project-aggregation-trigger-lambda-errors` | `AWS/Lambda` / `Errors` | `FunctionName` = aggregation trigger | `Sum > 0` | ~1 min |
| `project-sync-receiver-arm-lambda-errors` | `AWS/Lambda` / `Errors` | `FunctionName` = receiver arm | `Sum > 0` | ~1 min |
| `project-sync-receiver-system-status-check` | `AWS/EC2` / `StatusCheckFailed_System` | `InstanceId` = receiver | `Minimum > 0` for 5 min; triggers EC2 auto-recovery | ~5 min |
| `project-sync-receiver-instance-status-check` | `AWS/EC2` / `StatusCheckFailed_Instance` | `InstanceId` = receiver | `Minimum > 0` for 5 min; notify only | ~5 min |

The module `processing_pipeline` defines `project-demo-dlq-messages` (`AWS/SQS`
`ApproximateNumberOfMessagesVisible`, `QueueName` = processor DLQ), but `describe-alarms` did not
list it on 2026-12-22. Check the module state before relying on it.

### Testing a data path

Publish a harmless value under a test id, then read it back with the same query or dimensions the
alarm uses. Never publish a value that fires the alarm unless you want the email.

```
aws cloudwatch put-metric-data --namespace SDRPipeline --metric-name ProductsWritten ^
  --dimensions ContactId=alarmtest-<yyyymmddhhmm> --value 3 --unit Count --region eu-central-1
aws cloudwatch list-metrics --namespace SDRPipeline --metric-name ProductsWritten --region eu-central-1
```

- `put-metric-data` takes `Key=Value`. `Name=X,Value=Y` stores two dimensions named `Name` and `Value`.
  `get-metric-statistics`, `list-metrics` and alarm `Dimensions` do take `Name=X,Value=Y`.
- `list-metrics` must show the series under `ContactId` (or `InstanceId`), not under `Name` and `Value`.
- Datapoints appear after about a minute. Metrics Insights alarms: run the alarm's own query with
  `get-metric-data` and read the datapoint.
- The test series stays in `list-metrics` for 15 months and is matched by the `SCHEMA` alarms. Use a
  test value that does not breach (`ProductsWritten` 3, `VisualizationFailed` 0, `OptDriftDetected` 0).
- Live firing test, done 2026-12-22 (owner's request). Contact id `alarmtest-live-202612221408`; at 14:08:55Z
  `ProductsWritten=0` and `VisualizationFailed=1` were published under `ContactId`. `viirs-products-written-zero`
  went OK to ALARM at 14:10:12Z and `viirs-render-failed` at 14:10:19Z (about 80 s). `describe-alarm-history`
  shows the SNS action executed for both (topic `groundstation-noaa20-demo-contact-notifications`). The two
  `OptDriftDetected` alarms were not fired live (period 86400 s would hold them in ALARM for up to a day);
  their data path was verified instead (publisher dimension equals alarm dimension). No OK actions existed at
  that time, so the alarms returned to OK silently: `viirs-products-written-zero` at 17:09:12Z and
  `viirs-render-failed` at 17:09:19Z (about 3 h after firing -- this is the **old behaviour at period 3600**).
- Live firing test 2, done 2026-12-29 (period 300, OK actions applied). Contact id
  `alarmtest-live2-202612291521`. Zero #1 published at 15:21:53Z; `viirs-products-written-zero` went to ALARM
  at 15:22:33Z (40 s), `viirs-render-failed` at 15:23:01Z (68 s), SNS action executed on both. Zero #2
  published at 15:31:25Z (T0+10 min, while both alarms still in ALARM): no new notification (second event
  inside the red window; alarms act on state transitions, not on repeated breaches). Recovery to OK at
  ~15:47Z: OK actions executed at 15:47:01Z (`products-written-zero`) and 15:47:33Z (`render-failed`), about
  25 min after zero #1 and about 16 min after zero #2 reset the evaluation window. OK emails received. Zero
  #3 published hours later (after full recovery): both alarms went to ALARM again in about 1 min, SNS action
  executed; they then self-recovered in about 25 min with OK emails. **This is the measured behaviour at
  period 300 with OK actions.**
- Drift check (sync receiver, cold start `dryrun-alarms-drift1`, 2026-12-29 ~15:23Z): State Manager
  association ran by itself at 15:24:28Z, command `fb209ef4-03a7-4432-b173-0b8ac2625046` status Success,
  output "Receiver scripts, units and saved stream intact -- no drift", `OptDriftDetected` datapoint 0.0 at
  15:24Z, `sync-receiver-opt-drift` alarm OK. First successful run; the previous six runs (2026-12-11 to
  2026-12-18) all Failed because the SSM document called IMDS without an IMDSv2 token -- `INSTANCE_ID` and
  `REGION` were empty, the publish endpoint was invalid, and the association showed Success while the metric
  was never written. See the "SSM Documents on Instances With IMDSv2 Required" entry in
  `.kiro/steering/aws-knowledge.md`.
- Proof procedure for a drift check (aggregation instance, not yet proven live): start the instance, wait
  for the State Manager association to run (up to 24 h, or trigger manually), confirm a
  `list-command-invocations --instance-id <id>` entry with `Status: Success` and the expected output text,
  then confirm a `OptDriftDetected=0` datapoint in CloudWatch at the same time. `describe-association-executions
  Status: Success` alone is insufficient -- a stopped instance contributes an empty execution with no invocation.
- Blind spots: a fired alarm with period 300 and OK actions recovers with an email in about 25 min. A second
  event inside the red window raises no second notification (by design). The drift alarms have a 24-hour
  period: an OK there is not time-sensitive. A render killed before it publishes raises no zero alarm. The
  aggregation drift check has NOT been proven end-to-end on a live cold start (instance was not started for
  the 2026-12-29 test); prove it at its next start or by an explicit start.

### Historical series (before 2026-12-22)

`ProductsWritten`, `VisualizationFailed` (render job) and `OptDriftDetected` published before the fix
sit under two malformed dimensions: `Name=ContactId` and `Value=<contact id>` (for `OptDriftDetected`,
`Name=InstanceId` and `Value=<instance id>`). Query them with
`--dimensions Name=Name,Value=ContactId Name=Value,Value=<id>` and confirm the shape with `list-metrics`.
The `ContactId` series holds only datapoints from 2026-12-22 on. For a contact flown before that date,
check both forms. `scripts/verify_pass.py` and the Step 3 query above use the `ContactId` form only.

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
