---
inclusion: fileMatch
fileMatchPattern: "infra/**/*.tf|infra/**/*.tfvars|buildspecs/**|scripts/**/*.py|scripts/**/*.sh|lambdas/**/*.py|tests/**/*.py|docker/**"
---

# AWS Service Knowledge — Ground Station SDR Pipeline

> Inclusion note: this file is `fileMatch` (loads only when infra / compute / script / CI
> files are in context), not `always` -- the seven case studies below all pertain to those
> paths and are a heavy, growing payload. The two cross-cutting rules they imply (ASCII-only
> Terraform `description`/`name`/tag values; verify by product evidence, not exit code) are
> restated in the always-on `.kiro/steering/delegation-and-safety.md`, so they apply to every
> session regardless.

Project-local learnings about AWS service behaviour, constraints, and gotchas
encountered during live pipeline runs. Supplement to global AWS knowledge.

---

## CloudWatch — Metric-Math Alarms Over Sparse Log-Metric-Filter Metrics Can Miss Transient Bursts with Short Periods

**Symptom**: A CloudWatch metric-math alarm (`IF(m1 > 0 AND m2 == 0, 1, 0)`) stays OK
even though the burst condition was demonstrably true. CloudWatch StateReason reads:
`"Threshold Crossed: 1 datapoint [0.0 (<boundary-time>)] was not greater than the threshold"` —
the boundary time is the START of the period AFTER the burst, not the burst period itself.

**Live evidence (pipeline rerun)**:
- 22 chunks failed; `ChunksFailed` summed to 44 in window 15:51–15:59 UTC;
  `ChunksSucceeded=0` throughout. `AllChunksFailed` expression was true.
- Alarm evaluated the 14:00:00 bucket (value 0.0) and missed the 13:45 bucket (value 44).

**Root cause — two effects compound**:

1. **Log metric filter ingestion latency** (~1–5 min): the real m1=44 datapoint for the burst
   period has not been committed to CloudWatch when the alarm evaluates at the period boundary.

2. **Synthetic-zero timing with `default_value=0`**: `default_value=0` causes CloudWatch to
   emit a 0 for the new period immediately. At the period boundary, the fresh synthetic-zero
   is the "most recent complete period"; the latency-delayed burst data loses the race.

With period=900 (15-min buckets) these two effects combine: burst data is ≤5 min late,
the new 15-min period has an immediate 0.0, and CloudWatch takes the 0.0.

**❌ INCORRECT — short period with `default_value=0` and a transient one-bucket burst:**
```hcl
metric_query {
  id    = "m1"
  metric {
    stat   = "Sum"
    period = 900  # burst lasts 8 min; log filter latency can make data arrive late
  }
}
# evaluation_periods = 1
# CloudWatch may pick the adjacent synthetic-zero bucket instead of the burst bucket
```

**✅ CORRECT — period wide enough that the burst is fully contained and latency is absorbed:**
```hcl
metric_query {
  id    = "m1"
  metric {
    stat   = "Sum"
    period = 3600  # 60-min bucket: 8-min burst always lands inside; 5-min latency is negligible
  }
}
# evaluation_periods = 1
# At evaluation time the 60-min bucket is the last COMPLETE period;
# the next default_value=0 datapoint belongs to the [now, now+3600) bucket which is still open.
```

**Rule**: When using metric-math alarms on **sparse log-metric-filter metrics** (metrics that
only emit data when log events match, padded with `default_value=0`), set the period to span
the entire expected burst duration **plus** at least 2× the metric filter ingestion latency.
For log metric filters: burst duration (minutes) + 10-15 min latency headroom → use the next
standard CloudWatch period that comfortably exceeds that sum.

For a fan-out burst of ≤10 min: period=3600 is safe. For longer bursts, period=3600 may
not be sufficient — consider a dedicated single-metric filter on a terminal decision state
(Option A) instead.

**Key constraint**: `terraform validate` cannot test this. Schema validation passes
regardless of period length. The only way to validate alarm evaluation logic is to run
against real (or injected) metric data. Always verify alarm behavior with a live test or
metric injection before considering an alarm spec complete.

**Trade-off of wider period**: detection latency increases proportionally (≤60 min for
period=3600 vs. ≤15 min for period=900). Acceptable for batch/satellite-contact pipelines
where the execution has already completed by the time the alarm fires.

---

## CodeBuild — Metrics That Measure Build Output Must Be Emitted From the Buildspec, Not From the Dispatching Lambda

**Symptom**: A metric (e.g. `ProductsWritten`) is always published with value 0 even
though the pipeline produces the expected output and S3 shows the correct files.
Lambda logs say: `"ProductsWritten metric published: count=0"` at the moment of
CodeBuild dispatch.

**Live evidence (contact dcef1518, Oregon #7, 2026-10-17)**:
- Pass produced 9/9 products in S3 (confirmed).
- Lambda logged `count=0` at 21:40:35 — the exact moment `start_build()` returned.
- The CodeBuild render ran for ~10-15 minutes AFTER that timestamp.

**Root cause**: The Lambda called `cloudwatch.put_metric_data` immediately after
`codebuild.start_build()`.  `start_build()` is fire-and-forget — it returns a build
ID with no waiting.  The `products/{date}/{contact}/` prefix is empty at that moment;
the build writes to it minutes later.  The metric therefore always measured an empty
prefix → always published 0.

**Why unit tests missed it**: The moto test seeded the bucket with products BEFORE
calling `handle()`, then checked that `put_metric_data` was called.  It never
simulated the real lifecycle (dispatch first, products written later), so it passed
against the buggy code.

**❌ INCORRECT — measuring output from the dispatching Lambda:**
```python
# In Lambda handle():
build_id = self._submit_codebuild(...)   # returns immediately; build not done
self._publish_products_written_metric(bucket, date, contact_id)  # always 0
```

**✅ CORRECT — emit the metric from the buildspec post_build, after the upload:**
```yaml
# In the CodeBuild buildspec post_build:
- aws s3 sync /tmp/output/ "s3://${BUCKET}/products/${DATE}/${CONTACT_ID}/" ...
# Metric comes AFTER the sync — reflects real uploaded file count:
- PRODUCT_COUNT=$(aws s3 ls "s3://${BUCKET}/products/${DATE}/${CONTACT_ID}/" --recursive 2>/dev/null | wc -l | tr -d ' ')
- aws cloudwatch put-metric-data --namespace SDRPipeline --metric-name ProductsWritten --unit Count --value "${PRODUCT_COUNT}" --dimensions "Name=ContactId,Value=${CONTACT_ID}" || echo "WARNING:ProductsWritten metric publish failed (non-fatal)"
```

**IAM implication**: The buildspec runs under the CodeBuild service role, not the
Lambda execution role.  If the metric emission is moved to the buildspec, add
`cloudwatch:PutMetricData` (conditioned on `cloudwatch:namespace = SDRPipeline`) to
the **CodeBuild service role** policy — the Lambda execution role already has it but
that permission is no longer exercised for this metric.

**Verify window**: If a post-pass verification tool (`verify_pass.py`) uses an
execution-derived window of `exec_stop + N minutes`, N must be large enough to cover
the full build duration plus latency.  With the Lambda approach N=15 min was barely
sufficient; with the buildspec approach the build adds ~10-15 min → use N≥30 min.
The test asserting the window end must be updated to match.

**Test pattern for async build output metrics:**
```python
# ❌ INCORRECT — seeds products BEFORE handle(), encodes wrong lifecycle:
def test_old():
    self._seed_products(s3, count=3)  # products exist at dispatch time → wrong
    result = orchestrator.handle(event)
    mock_cw.put_metric_data.assert_called_once()  # passes against buggy code

# ✅ CORRECT — regression gate: Lambda must NOT call put_metric_data:
def test_regression():
    # No products seeded — correct state at dispatch time
    result = orchestrator.handle(event)
    mock_cw.put_metric_data.assert_not_called()  # FAILS against old buggy code

# ✅ CORRECT — structural contract: buildspec contains metric emission after sync:
def test_buildspec_contract():
    spec = handler.SATDUMP_BUILDSPEC
    upload_pos = spec.find("aws s3 sync /tmp/output/")
    metric_pos = spec.find("put-metric-data")
    assert metric_pos > upload_pos  # metric emission follows upload, not before
```


---

## IAM & EC2 — `description` Fields Reject Non-ASCII; `terraform validate` Will NOT Catch It

**Symptom**: `terraform validate` passes and the plan is clean, but `terraform apply` fails at
resource-creation time with, for IAM roles:
```
api error ValidationError: 1 validation error detected: Value at 'description' failed to
satisfy constraint: Member must satisfy regular expression pattern:
[\u0009\u000A\u000D\u0020-\u007E\u00A1-\u00FF]*
```
and for EC2 security groups:
```
api error InvalidParameterValue: Value (...) for parameter GroupDescription is invalid.
Character sets beyond ASCII are not supported.
```

**Root cause**: Prose written with a word-processor / LLM-generated comments often contains
**em-dash `—` (U+2014)**, en-dash `–` (U+2013), smart quotes, `×` (U+00D7), arrows `→`, or an
ellipsis `…`. When these characters leak into a `description =` **argument value** (not just a
comment), AWS rejects them:
- **IAM** `CreateRole` allows `\u0020-\u007E` + `\u00A1-\u00FF` (so Latin-1 like `×` is OK for
  IAM but the em-dash `\u2014` is NOT).
- **EC2** `CreateSecurityGroup` `GroupDescription` is **stricter — ASCII only** (`\u0020-\u007E`),
  so even a Latin-1 character fails.

`terraform validate` only checks HCL schema, not AWS API string constraints, so this passes
validation and only fails on the live `apply` — a partial-apply hazard (some resources create
before the failing one aborts the run).

**❌ INCORRECT — em-dash in a description argument:**
```hcl
resource "aws_security_group" "fanout" {
  description = "Batch fan-out compute instances — no inbound; HTTPS egress only"  # U+2014 → apply fails
}
resource "aws_iam_role" "spot_fleet" {
  description = "Spot Fleet IAM role — schema requirement for SPOT CE type"        # U+2014 → apply fails
}
```

**✅ CORRECT — ASCII only in every `description`:**
```hcl
resource "aws_security_group" "fanout" {
  description = "Batch fan-out compute instances - no inbound; HTTPS egress only"
}
resource "aws_iam_role" "spot_fleet" {
  description = "Spot Fleet IAM role - schema requirement for SPOT CE type"
}
```

**Rule**: Keep `description` (and `name`/tag) argument values ASCII-only. Before `apply`, grep
the module for non-ASCII — this catches it where `validate` cannot:
```powershell
$env:PYTHONUTF8="1"; Select-String -Path "infra/modules/<mod>/*.tf" -Pattern "[^\u0000-\u007F]"
```
It should return nothing. Safest to keep comments ASCII too, so a later copy-paste of comment
prose into a description cannot reintroduce the problem. Replace `—`/`–`→`-`, `×`→`x`, `→`→`->`,
smart quotes→`"`/`'`, `…`→`...`.


---

## AWS Batch on EC2 Spot — Five Launch-Blocking Gotchas Found by a Live Canary (none caught by `terraform validate`)

A single-chunk canary job on a new Batch-on-Spot compute environment surfaced FIVE
distinct, sequential failures before a job could run — every one invisible to
`terraform validate` and most invisible to a dry plan. Run a canary before wiring Batch into
any orchestrator.

**1. Org SCP requires an `Owner` request-tag on EC2 instance/volume/vpc creation.**
Symptom: job stuck `RUNNABLE` forever, `desiredvCpus>0` but zero instances; CloudTrail
`RunInstances` → `Client.UnauthorizedOperation ... explicit deny in a service control policy`.
Decode with `aws sts decode-authorization-message` (needs admin creds) → statement
`DenyEC2ResourceWithoutOwnerTag`, condition `aws:RequestTag/Owner` must be present.
Fix: the Batch launch template `tag_specifications` for BOTH `instance` and `volume` must carry
the `Owner` tag (merge the common tag set). CE `compute_resources.tags` alone is not enough —
the volume needs it too.

**2. Org SCP / EBS guardrail requires encrypted root volume; AMI default is unencrypted.**
Symptom: `RunInstances` denied on `volume/*`, OR instances launch then self-terminate.
The ECS-optimised AL2023 AMI root volume is `Encrypted:false` and account EBS-encryption-by-default
may be off. Fix: launch template `block_device_mappings` with `ebs { encrypted = true }`.

**3. Customer CMK on a Spot EBS volume → `Client.InvalidKMSKey.InvalidState`.**
Symptom: instances launch (RunInstances SUCCESS) then immediately TERMINATE; check
`describe-instances ... StateReason` → `Client.InvalidKMSKey.InvalidState: The KMS key provided
is in an incorrect state` (even though the key is ENABLED). Root cause: with EC2 Spot, the EBS
volume is created by the EC2 Spot **service-linked role** (in an AWS-owned account) which cannot
use a customer CMK unless the CMK key policy grants it. Fix for a throwaway root volume: use
`encrypted = true` with **no `kms_key_id`** → the `aws/ebs` AWS-managed key, which the Spot SLR
can always use. The root volume is ephemeral scratch; the science product is encrypted with the
CMK in S3. Don't grant the Spot SLR access to the pipeline CMK just for a scratch disk.

**4. Launch-template version pinning — `$Latest`/`$Default` do NOT force CE re-resolution.**
Symptom: you fix the launch template, apply, but the CE keeps launching the OLD template content.
Root cause: AWS Batch resolves the LT version when the CE is created/updated; an in-place LT
update does not re-trigger CE resolution, and `version = "$Latest"`/`"$Default"` are static
strings that produce no Terraform diff when the underlying version number advances. Fix: on the
LT set `update_default_version = true`, and on the CE set
`launch_template { version = aws_launch_template.X.latest_version }` (the NUMERIC attribute).
The number changes on every LT edit → CE attribute diff → CE replacement (pair with
`create_before_destroy` + `compute_environment_name_prefix`) → Batch re-resolves the LT.
Beware: `latest_version` in a computed chain can throw `Provider produced inconsistent final
plan` when applying a SAVED plan file — re-run `terraform apply` WITHOUT the stale `-out` plan
(let it recompute) and it succeeds.

**5. Root volume must fit the DECOMPRESSED image, not the compressed size.**
Symptom: job reaches `STARTING`, container `PENDING` for 20-40 min, then task STOPPED with
`CannotPullContainerError: failed to register layer: write /opt/.../file: no space left on
device`. Root cause: the SDR image is ~20 GiB COMPRESSED; Docker decompresses all layers onto
the root volume at pull time, and a 60 GiB volume (sized only for `/tmp` scratch) overflows. Fix:
size the root volume for decompressed-image + OS + scratch. For the ~20 GiB SDR image → 200 GiB
gp3 (ephemeral, deleted on termination, negligible real cost). Check image size with
`aws ecr describe-images --query 'imageDetails[].imageSizeInBytes'`.

**6. Batch `Ref::` parameter substitution works in `command`, NOT in `environment[].value`.**
Symptom: container runs but fails immediately with the LITERAL string, e.g.
`Invalid bucket name "Ref::input_bucket"`. Root cause: a job definition that wires
`environment = [{ name = "INPUT_BUCKET", value = "Ref::input_bucket" }]` does NOT get the
`Ref::` resolved — `Ref::` placeholders are only substituted inside the `command` array.
Fix: pass the real values as environment variables at submit time via
`containerOverrides.environment` (which is exactly how a Step Functions `submitJob` Map passes
per-item values), rather than relying on `Ref::` in the job-definition `environment`. The SFN
`:::batch:submitJob.sync` integration sets `ContainerOverrides.Environment[]` per item.

**Overall rule**: a Batch compute environment reporting `VALID/ENABLED/Healthy` proves only that
the CONFIG was accepted — it does NOT prove an instance can launch, encrypt, pull the image, and
run. Always run a one-chunk canary end-to-end before wiring Batch into a production orchestrator.


---

## Step Functions + `batch:submitJob.sync` — Needs `events:PutRule` on the Batch Managed Rule, and IAM Propagation Can Fail the Same-Apply SFN Update

**Symptom**: `terraform apply` that (a) creates/updates the SFN execution role's inline policy
AND (b) updates the state-machine definition to use `arn:aws:states:::batch:submitJob.sync` in
the SAME apply fails with:
`UpdateStateMachine ... AccessDeniedException: '<sfn-role>' is not authorized to create managed-rule`
even though the policy granting `events:PutRule` was just created in the same run.

**Root cause (two parts)**:
1. The `.sync` (synchronous) service integrations for Batch (and ECS, etc.) require Step
   Functions to create an **EventBridge managed rule** (`StepFunctionsGetEventsForBatchJobsRule`)
   so it can receive job-state-change events. The SFN role therefore needs
   `events:PutRule`, `events:PutTargets`, `events:DescribeRule` on
   `arn:aws:events:REGION:ACCOUNT:rule/StepFunctionsGetEventsForBatchJobsRule` — this is in
   addition to `batch:SubmitJob` / `batch:DescribeJobs` / `batch:TerminateJob`.
2. Even with the policy correct, IAM is eventually-consistent. When Terraform creates the inline
   policy and then calls `UpdateStateMachine` milliseconds later, the policy may not have
   propagated to the SFN service's authorization check yet, so the update is denied.

**Fix**: the policy was already correct; simply **re-run `terraform apply`** after a short delay
(~15 s). The second apply finds the policy propagated and the `UpdateStateMachine` succeeds. The
first apply is not "wrong" — it created the IAM policy (and any other non-dependent resources);
only the SFN update raced the IAM propagation. This is benign and self-healing on retry.

**IAM policy the SFN role needs for `batch:submitJob.sync`:**
```
batch:SubmitJob     -> job-queue ARN + job-definition ARN (unversioned name form is fine)
batch:DescribeJobs  -> "*"  (not resource-scopeable)
batch:TerminateJob  -> "*"  (not resource-scopeable; required by .sync cleanup)
events:PutRule / PutTargets / DescribeRule
                    -> arn:aws:events:REGION:ACCOUNT:rule/StepFunctionsGetEventsForBatchJobsRule
```

**Rule**: when adding a `.sync` Batch/ECS integration to a Step Functions state machine, grant
the managed-rule EventBridge permissions in the SAME change, and expect that the first apply
after creating those permissions may need one retry due to IAM propagation. Budget for a
re-apply rather than treating the first `AccessDeniedException: not authorized to create
managed-rule` as a code defect.


---

## PowerShell + bash Subshell -- SSO Token Not Inherited by `bash script.sh`

**Symptom**: `aws s3 cp ... --sse aws:kms` fails with
`An error occurred (InvalidToken) when calling the PutObject operation: The provided token is
malformed or otherwise invalid` -- but ONLY when the AWS CLI is invoked from inside a `bash`
subshell (`bash scripts/deploy_foo.sh`). Running the exact same `aws s3 cp` DIRECTLY in
PowerShell succeeds. `aws sts get-caller-identity` works in both.

**Root cause**: On Windows, invoking `bash scripts/foo.sh` from a PowerShell session starts a
subshell that does NOT reliably inherit the PowerShell session's AWS environment / refreshed SSO
credential context. The bash subshell resolves credentials from a stale/incomplete view of the
SSO cache, so a write that requires a fresh token (S3 PutObject, KMS) is rejected with
`InvalidToken`, while a read-only STS call that the stale token still covers appears to work --
masking the real cause.

**Fix**: run the AWS CLI commands DIRECTLY in PowerShell rather than wrapping them in a bash
script, OR ensure the bash subshell is explicitly passed the environment. For a one-shot upload,
the direct PowerShell form is simplest and always picks up the current session:
```powershell
$env:AWS_PROFILE="..."; $env:AWS_REGION="eu-central-1"
aws s3 cp scripts/aggregation_entrypoint.sh "s3://.../software/aggregation_entrypoint.sh" \
  --sse aws:kms --sse-kms-key-id "<cmk>"
```

**Rule**: when a `bash`-wrapped AWS command fails with `InvalidToken` on Windows but
`get-caller-identity` succeeds, do NOT assume the SSO session is broken and force a re-login
loop -- first re-run the SAME command directly in PowerShell. If that works, the problem was the
bash subshell's credential inheritance, not the session. The repo's `scripts/deploy_*.sh` helpers
are fine on Linux/CI but on a Windows operator box prefer the direct PowerShell `aws` invocation.


---

## Ground Station - Demod/Decode Mission Profile Offers 0 Contacts (two silent config defects)

**Symptom**: `list-contacts --status-list AVAILABLE` returns 0 contacts on every ground station for a
demod/decode (sync) mission profile, while the DigIF profile for the same satellite gets 20-40 contacts
per station. No error anywhere: configs create fine, the dataflow endpoint group is `HEALTHY`, AWS
support confirms the account is onboarded for demod/decode.

**Root cause (isolated 2026-11-18 against AWS's own `AquaSnppJpss.yml`, single-factor trials 7-8):**
two independent defects, each sufficient on its own to suppress every offer.

1. **`DataflowEndpointConfig` without `dataflowEndpointRegion`.** The API marks it optional; without it
   the profile gets no contacts.
2. **`unvalidatedJSON` re-serialised by Terraform `jsonencode`.** A semantically identical demod/decode
   config gets 0 contacts when its JSON string is compact with keys sorted alphabetically; the AWS sample
   string (original key order, `type` first) gets contacts. Key order vs whitespace not isolated.

**INCORRECT:**
```hcl
dataflow_endpoint_config = {
  dataflow_endpoint_name = local.dataflow_endpoint_name          # no region -> 0 contacts
}
demodulation_config = {
  unvalidated_json = jsonencode({ type = "QPSK", qpsk = { ... } }) # keys get sorted -> 0 contacts
}
```

**CORRECT:**
```hcl
dataflow_endpoint_config = {
  dataflow_endpoint_name   = local.dataflow_endpoint_name
  dataflow_endpoint_region = data.aws_region.current.id
}
demodulation_config = {
  # AWS sample string verbatim (key order preserved) - never jsonencode. templatefile() only
  # substitutes the two numbers and keeps the file's bytes otherwise.
  unvalidated_json = templatefile("${path.module}/files/jpss1_demodulation.json.tpl", {
    center_frequency_mhz = var.center_frequency_mhz
    symbol_rate_msps     = var.symbol_rate_msps
  })
}
decode_config = {
  unvalidated_json = file("${path.module}/files/jpss1_decode.json")
}
```
(As implemented in `infra/modules/sync_pipeline/groundstation.tf`. The payload files are pinned to LF
in `.gitattributes`: a CRLF checkout would change the bytes sent to AWS.)

**Rule**: for Ground Station `unvalidatedJSON` fields, pass the AWS-validated JSON string verbatim;
do not round-trip it through `jsonencode`/`ConvertTo-Json`, which reorder keys. Always set
`dataflowEndpointRegion`. `terraform validate` and a `HEALTHY` endpoint group prove nothing here: the
only test is `list-contacts` against the profile (`scripts/gs_list_sync_contacts.ps1`). When a profile
gets no contacts, bisect against the AWS template with throwaway profiles rather than reasoning from docs.

---

## AWS Batch + Image-Build CodeBuild -- A Container Job Runs Image-Baked Code, So the Image Must Be Rebuilt From the Branch That Holds the New Code

**Symptom**: A Batch job (job definition, queue, IAM, image URL all correct) reaches STARTING
then FAILED with statusReason "Essential container in task exited". The container log group shows
a single line:
```
/bin/bash: /opt/scripts/viirs/render_entrypoint.sh: No such file or directory
```
The image pulled fine (so ECR auth, the execution role, and the image URL are correct) -- the
script the `command` execs simply is not inside the image at that path.

**Live evidence (Stage 3 render -> Batch, contact dcef1518, 2026-10-22)**:
- The render job definition command is `["/bin/bash","/opt/scripts/viirs/render_entrypoint.sh"]`.
- `docker/viirs-visualization/Dockerfile` bakes the scripts in with `COPY scripts/ /opt/scripts/`.
- `render_entrypoint.sh` existed ONLY on the feature branch `med-pass-cspp-codebuild`, never
  merged to `main`.
- The image-build CodeBuild project `groundstation-noaa20-viirs-docker-build` has
  `sourceVersion = "main"` and source type GITHUB. Triggering `start-build` with no override
  rebuilt the image from `main`, which has no `render_entrypoint.sh` -> the file was absent in
  the pushed `:latest` -> every render job failed with "No such file or directory".

**Root cause**: An AWS Batch (or ECS/Fargate) container job runs the code that was baked INTO the
image at build time, not the code in your working tree or on your feature branch. The image is
produced by a separate image-build step (here a CodeBuild project) that pulls from a configured
source ref. If that ref (`sourceVersion`) points at a branch that does not yet contain the new
code, rebuilding the image is a no-op for your change: the job keeps running stale (or missing)
code. "I rebuilt the image" is necessary but NOT sufficient -- it must be rebuilt from a ref that
actually contains the change.

**Fix (validate-from-the-branch, without mutating `main` or the project config)**:
1. Commit AND push the feature branch to the remote the CodeBuild project reads
   (CodeBuild pulls from the remote, not your local clone).
2. Trigger the rebuild pinned to that branch with a one-off variable override:
   `aws codebuild start-build --project-name <image-build-project> --environment-variables-override name=REPO_BRANCH,value=<branch>,type=PLAINTEXT --timeout-in-minutes-override 120`.
   The inline buildspec does its own `git clone` of `$REPO_BRANCH`, so `--source-version` is
   ignored. The override applies to a single build without editing the project / Terraform.
3. Confirm the new image actually contains the change before re-validating: check the ECR push
   time advanced (`aws ecr describe-images ... --query 'imageDetails[0].imagePushedAt'`) and the
   image content is right (SDR image: `config/jpss1.pn-encoded.xml` present), then re-run the
   Batch job.

**Interaction with the strangler cutover (important ordering hazard)**: if the orchestrator has
already been flipped to the Batch path (e.g. `RENDER_COMPUTE=batch`) and applied, the PRODUCTION
render is pointing at `:latest` while `:latest` may still be the stale image. Any real contact
that dispatches a render in that window runs the wrong code. Two mitigations: (a) rebuild from the
correct branch BEFORE (or immediately after) applying the flip, or (b) keep the flag on the legacy
path until the image is confirmed rebuilt. Here the SFN catches a visualization failure so the
pipeline still SUCCEEDS (products just are not produced), but the render silently does nothing
until the right image is live.

**Verify-completion, not exit-code**: a Batch job SUCCEEDED means the container exited 0, which is
NOT proof the work happened (same dispatch-vs-completion trap as the CodeBuild ProductsWritten
bug). Confirm the entrypoint's post-upload evidence: the `ProductsWritten` metric with a non-zero
count emitted AFTER the `aws s3 sync`, the `render_entrypoint.sh complete` log line, and fresh
object timestamps under `products/<date>/<contact>/`. Both branches (satdump count=11, nasa
count=14) were confirmed this way before Stage 3 was called done.

**Rule**: for any container-based compute (Batch/ECS/Fargate) whose code is image-baked via
`COPY`, treat the image-build source ref as part of the deploy. When the code is on a feature
branch, rebuild the image with `--environment-variables-override name=REPO_BRANCH,value=<branch>,type=PLAINTEXT` and verify the ECR push time advanced,
BEFORE running any validation -- and prefer verifying the job's product/metric evidence over its
exit status.

---

## EC2 with a Secondary ENI Gets No Public IP -- SSM Silently Never Registers

**Symptom**: instance `running`, status checks `ok`, role has `AmazonSSMManagedInstanceCore`,
yet `aws ssm describe-instance-information` never lists it and `list-commands` shows no
command was ever run. Every SSM Run Command step (PREPASS arm, post-contact finish) would fail.

**Root cause**: the sync receiver has a second ENI (the Ground Station dataflow ENI, device 1).
AWS does not auto-assign a public IPv4 to an instance with more than one network interface,
even in a subnet with `MapPublicIpOnLaunch = true`. The default VPC has an IGW but no NAT and
no VPC endpoints, so the SSM agent (and `aws s3 cp`) has no egress path.

**❌ INCORRECT**: assume "public subnet + IGW + SSM role" is enough for a multi-ENI instance.

**✅ CORRECT**: give the primary ENI an egress path -- an `aws_eip` on
`aws_instance.X.primary_network_interface_id` (cheap), or VPC endpoints for ssm, ssmmessages,
ec2messages, kms, monitoring + an S3 gateway endpoint (no public IP, ~40 USD/month).

**Rule**: after creating any instance driven by SSM, start it once and confirm it shows
`PingStatus = Online`. "Healthy" EC2 status checks say nothing about SSM reachability.

---

## Amazon Linux 2023 Ships Python 3.9 -- PEP 604 Annotations Crash at Import

**Symptom**: `TypeError: unsupported operand type(s) for |: 'type' and 'NoneType'` at a
`def f(...) -> bytes | None:` line; a nohup'd listener dies before binding. Local tests pass
because the dev box runs Python 3.12.

**❌ INCORRECT**: `def extract(packet: bytes) -> bytes | None:` in a script that runs on the
instance's system python3 (3.9).

**✅ CORRECT**: `from __future__ import annotations` at the top (or `Optional[bytes]`), and a test
that parses the file with `ast.parse(src, feature_version=(3, 9))`.

**Rule**: scripts executed by the instance's system interpreter must target that interpreter's
version, not the dev venv's. Dry-run them on the real instance before a paid contact.

---

## `aws_eip` on a Multi-ENI Instance -- Keep `associate_with_private_ip`

**Symptom**: dropping `associate_with_private_ip` from an `aws_eip` that targets
`network_interface = aws_instance.X.primary_network_interface_id` makes the in-place update
DISASSOCIATE the EIP, then fail to re-associate with
`InvalidInstanceID: There are multiple interfaces attached to instance ... Please specify an
interface ID`. The instance is left with no egress (live 2026-11-20, sync receiver).

**❌ INCORRECT**: `network_interface = ...primary_network_interface_id` alone ("the private IP is
unstable, and the default is the primary address anyway").

**✅ CORRECT**: keep both `network_interface` and `associate_with_private_ip =
aws_instance.X.private_ip`. The primary ENI's private IP does not change across stop/start in a
VPC, so pinning it is safe.

**Rule**: treat an EIP change on a multi-ENI instance as a possible egress outage: check
`aws ec2 describe-addresses` shows the association right after the apply.

---

## Ground Station Dataflow Endpoint -- Security Group Is NOT the Agent Pattern

**Symptom**: no error anywhere, but no UDP frames would reach the receiver (found by reading the
doc during Contact #8 dry-run preparation, before it could bite): the SG had prefix-list ingress and
no UDP egress.

**Root cause**: two different Ground Station patterns exist. The Ground Station AGENT (downlink to
EC2 over public IPs) needs ingress from the `com.amazonaws.global.groundstation` prefix list. A
DATAFLOW ENDPOINT (DFEG) makes Ground Station create an ENI in OUR subnet with the DFEG security
group, and that ENI sends UDP from a private IP to the receiver. Prefix-list rules never match that
traffic, and an SG with no UDP egress drops it at the source ENI.

**❌ INCORRECT**: ingress UDP from the Ground Station prefix list (public IPs), no UDP egress, for a
dataflow endpoint receiver.

**✅ CORRECT**: one shared SG used by the receiver and the DFEG, with `self = true` UDP ingress AND
egress on the stream port (`infra/modules/sync_pipeline/ec2.tf`). Doc:
https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.vpc-configuration.html

**Rule**: read the doc for the exact delivery mechanism before writing SG rules. Validate with a
canary in the same subnet and SG (`lambdas/network_canary`, `docs/SYNC_DRY_RUN.md` Step 1b).

---

## EC2 -- DescribeInstances Right After StartInstances Can Return the Previous Stopped State

**Symptom**: `receiver_arm` raised "failed to start" 91 ms after `StartInstances` in the 2026-11-23
dry run, while the instance then started normally. The poll saw `stopped` with a stale
`StateReason` (e.g. `Client.InvalidKMSKey` left over from an earlier failed start).

**Root cause**: EC2 is eventually consistent. A `DescribeInstances` issued immediately after
`StartInstances` can still return the pre-call state (`stopped`) and its old `StateReason`.

**❌ INCORRECT**: poll once after `StartInstances` and raise if the state is `stopped` (or the
`StateReason` looks like an error).

**✅ CORRECT**: treat `stopped` as a failure only after observing a transition out of `stopped`
(`pending`/`running`) and a later return to `stopped`, or after a grace period (tens of seconds)
has elapsed since `StartInstances`. Never fail on the first poll.

**Rule**: a stale `StateReason` is not evidence of a current failure; judge the start by the state
transition, not by one early read.

---

## Ground Station Dataflow Endpoint Streams Are DTLS -- the Receiver Must Run the Dataflow Endpoint Application

**Symptom**: contact ends `FAILED` with an EMPTY `errorMessage` (contact and dataflow). The
receiver's UDP listener gets ~1 small packet per second (~127 bytes) for the whole pass and no
frames. Hex: every packet starts `16 fe ff` (DTLS handshake record; record-layer `fe ff` is
conventional) with type `01` and `client_version` `fe fd` = DTLS 1.2
(ClientHello). Live: contact #9, 2026-11-26.

**Root cause**: dataflow endpoint streams are encrypted with DTLS (self-signed certificates).
Ground Station opens a DTLS session to the endpoint and only streams data once it is
established. A raw UDP socket never answers the ClientHello, so no data is ever sent and the
contact is adjudicated FAILED.

**❌ INCORRECT**: a plain AMI + a custom UDP listener bound on the DFEG endpoint address/port,
expecting plain VITA-49 datagrams.

**✅ CORRECT**: run the AWS-supplied dataflow endpoint application on the receiver. AWS shares
private AMIs with it after onboarding (`groundstation-al2023-ddx2.6.2-ami-*`, owner
575398917104; find with `aws ec2 describe-images --executable-users self --filters
Name=name,Values=*roundstation*`). The application terminates DTLS and egresses the decrypted
stream locally for your own processing.

**Rule**: a canary that sends plain UDP proves the network path only. For the dataflow endpoint
pattern, the endpoint software (DTLS) is part of the path and must be in the design before the
first paid contact.

---

## DDX (Ground Station Dataflow Endpoint App) AMI -- Three Boot Traps

Found by inspecting `groundstation-al2023-ddx2.6.2-ami-*` on 2026-11-26 (`docs/DDX_AMI_INSPECTION.md`).

1. **vCPU floor.** `rtlogic-ddx.service` pins `CPUAffinity=2..15`.
   ❌ a 2-vCPU type (`c6i.large`): `status=215/CPUAFFINITY`, DDX never starts.
   ✅ >= 4 vCPUs (`c6i.xlarge`): DDX `active`.
2. **First-boot NIC re-pin.** `ddx-stream-nic-firstboot.service` rewrites the stream's
   `wanConfigDevice` to the NIC of the first default route if the saved name is gone.
   ❌ relying on the AMI's pre-built stream with a Ground Station ENI on `eth1`: DDX may end up
   listening on `eth0`.
   ✅ user data writes `customer_stream_config.json` with `"wanConfigDevice": "eth1"`, runs
   `configure_streams.py` then `save_default_config.py` (AWS template pattern).
3. **Default route via the secondary ENI.** With two ENIs, the first boot may install the default
   route on `eth1` first; with no public IP there, SSM/S3 time out and the SSM agent hibernates.
   ❌ two ENIs, EIP only on `eth0`, default routing left to DHCP order.
   ✅ pin egress to `eth0` (no default route on `eth1`) in user data; verify SSM Online after the
   first boot of a new receiver.

---

## EC2 -- Instance Tags Are Not Readable From IMDS Unless instance_metadata_tags Is Enabled

**Symptom**: the receiver listener cannot learn its contact id. `curl .../latest/meta-data/tags/instance/SyncContactId` returns 404 even though `describe-tags` shows the tag. Or the tag read works on IMDSv1 but not with the IMDSv2 token.

**Root cause**: "access to tags in instance metadata" is off by default. It is an instance option (`metadata_options.instance_metadata_tags = "enabled"`), and the tag key must be IMDS-safe (no spaces or `/`). Tags written later (after launch, even on a stopped instance) show up after the next start.

❌ INCORRECT: read the contact id from a file pushed over SSM, or from an IMDS path with the option left at its default.

✅ CORRECT: `instance_metadata_tags = "enabled"` in the `aws_instance` `metadata_options` (`infra/modules/sync_pipeline/ec2.tf`); `receiver_arm` writes the tag `SyncContactId` with `ec2:CreateTags` (works on a stopped instance, IAM limited to that one key); the listener does the IMDSv2 token PUT (`/latest/api/token`, `X-aws-ec2-metadata-token-ttl-seconds`), then GETs `/latest/meta-data/tags/instance/SyncContactId` with the token. Terraform must `ignore_changes` the tag (the Lambda owns it).

**Rule**: a value set by a Lambda at runtime and read on the instance goes through a tag plus `instance_metadata_tags`, not through a file. Changing `metadata_options` is an in-place change, but check the plan: it must not replace the instance by accident.

---

## DDX Receiver -- Pin the Stream NIC AND the Default Route Explicitly; Allow Only 4+ vCPU Types

Builds on "DDX AMI -- Three Boot Traps" above (implementation in `scripts/receiver_user_data.sh.tftpl` and `sync_receiver_provision.sh`).

**Symptom**: DDX is `active` but the DTLS session never establishes, or the instance is up but SSM stays Offline after a rebuild. A 2-vCPU type is silently accepted by Terraform and DDX dies with `status=215/CPUAFFINITY`.

**Root cause**: the pins are side effects of boot order unless the user data states them: the stream follows the first default route, and the default route follows DHCP order across two ENIs. The vCPU floor is only enforced by systemd on the instance.

❌ INCORRECT: trust the AMI's saved stream and DHCP route order; leave `receiver_instance_type` a free string.

✅ CORRECT: (1) stream `wanConfigDevice` = `eth1` written by user data and saved; (2) log the default routes and WARN if one is on the dataflow device (`eth0` only); (3) `receiver_instance_type` has a Terraform `validation` allow-list of five types, all >= 4 vCPUs: `c6i.xlarge`, `c6i.2xlarge`, `c6i.4xlarge`, `c5.xlarge`, `m6i.xlarge` (`infra/modules/sync_pipeline/variables.tf`); (4) `receiver_arm` verifies readiness (health script) before AOS.

**Rule**: encode a vendor floor (vCPU count) as a plan-time validation, not as a runtime surprise. The same applies to a NIC or route assumption: state it and check it.

[PLACEHOLDER task 15.4: what the first dry run and first DDX contact teach (timing, DTLS handshake evidence, health-script gaps). Fill in; do not guess.]

---

## Test Guards -- Three Ways an ASCII/Lint Guard Passes Without Checking Anything

Found while building `tests/test_terraform_ascii.py` (G11). A guard that cannot fail is worse than none.

1. **cwd-relative paths pass vacuously.** ❌ `Path("infra").glob("**/*.tf")` run from another directory finds zero files and the test is green. ✅ anchor on the test file (`Path(__file__).resolve().parents[1]`) and assert that at least one file was scanned.
2. **`/*` inside a string is not a block comment.** ❌ a scanner that treats any `/*` as a comment opener (a glob or URL in a description) hides every later violation, and undercounted the known debt (18 instead of 28). ✅ a lexer that tracks string, interpolation, line-comment and block-comment state; `//` in a URL string is not a comment either.
3. **A heredoc body is a value, not a comment.** ❌ skipping lines that start with spaces or look like prose inside `<<-EOT`. ✅ scan heredoc bodies as values; non-ASCII there fails `terraform apply` the same as in a quoted string.

**Rule**: for every guard, add a self-test that must fail (fixtures built with `chr()` so the test file stays ASCII) and a non-empty-scope assertion.

---

## Python Test Environment -- Keep the Venv on the Production Lambda Runtime

**Symptom**: tests fail on import of compiled modules (`ModuleNotFoundError` / `ImportError: DLL load failed`) in `test_env`, although the same code passes in CI or Lambda.

**Root cause**: `test_env` was built on Python 3.14 while the installed wheels were `cp312` (and Lambda runs `python3.12`). A compiled extension built for cp312 does not load on a 3.14 interpreter; pure-Python packages hide the mismatch.

❌ INCORRECT: bump the local interpreter ahead of the Lambda runtime, or reuse a venv after changing the system Python.

✅ CORRECT: rebuild `test_env` on 3.12.x (the production runtime), check `./test_env/Scripts/python.exe --version` before running the suite, and treat any runtime upgrade (Lambdas, the VIIRS image, `test_env`) as one separate change (`docs/LESSONS_SYNC_FIRST_CONTACTS.md`). The receiver's on-instance scripts run on the DDX AMI system Python 3.9: keep them free of 3.10+ syntax.

**Rule**: the test interpreter must match the deployed runtime; a green suite on a different minor version proves less than it appears to.
---
## Terraform -- aws_eip with network_interface Re-associates a Terminated Instance on Replacement
**Symptom**: after an `aws_instance` replacement, apply fails with `InvalidInstanceID: The terminated instance i-... is not in a valid state for this operation` on the `aws_eip`.
**Root cause**: an `aws_eip` that carries `network_interface` / `associate_with_private_ip` owns the association inline. On replacement the provider re-associates with the instance id held in state, which is now terminated.
❌ INCORRECT: `resource "aws_eip" "x" { network_interface = aws_instance.x.primary_network_interface_id  associate_with_private_ip = ... }`
✅ CORRECT: keep `aws_eip` as the allocation only and add `aws_eip_association` with `network_interface_id = aws_instance.x.primary_network_interface_id`, `private_ip_address` and `allow_reassociation = true`. The association is replaced with the instance and the public IP is kept.
**Rule**: never put the association inside the `aws_eip` of a replaceable instance. Adopt a live association with an `import` block, removed after the first apply.

---
## Tests -- External API Fixtures Must Be Captured, Not Hand-written
**Symptom**: unit tests green, but the cutover failed with `provisioning.failed` at readback: the code expected a flat stream list while the real DDX REST returns the `streamConfigs` attribute model.
❌ INCORRECT: write the fixture for an external API by hand from the shape of the config file that feeds it.
✅ CORRECT: capture the response from the real system and commit it verbatim (`tests/fixtures/ddx_rest_streamconfigs.json`); derive failure cases by mutating copies of it, and assert the old wrong shape is rejected.
**Rule**: the input shape and the readback shape of an API can differ; a hand-written fixture only proves the code agrees with the author's assumption. The cutover caught this and the unit tests could not.

---
## systemd-networkd -- Drop-ins Merge by File Name; amazon-ec2-net-utils `eni.conf` Beats a `10-` Drop-in
**Symptom**: eth1 (stream NIC) carried a main-table default route (`default via 172.31.16.1 dev eth1 metric 513`) although a drop-in set `UseGateway=false`; health check C6 failed at cutover (2026-12-11).
**Root cause**: networkd merges drop-ins with the same file name across `/etc` and `/run`, then applies them in lexical order; for the same key the later name wins. amazon-ec2-net-utils writes `eni.conf`, which re-enables `UseGateway`. `10-sync-receiver-no-default-route.conf` sorts before `eni.conf`, so the drop-in lost.
❌ INCORRECT: `10-sync-receiver-no-default-route.conf` with `[DHCPv4] UseGateway=false` (overridden), or `UseGateway` under `[DHCPv6]` (the key does not exist there).
✅ CORRECT: name the drop-in `zz-sync-receiver-no-default-route.conf` so it sorts last, use `[IPv6AcceptRA]` for the IPv6 side, and fail loudly at boot if `ip route show default dev eth1` is not empty.
**Rule**: a drop-in that must override a vendor or agent-generated one needs a name that sorts after it; verify the effective result (`networkctl status`, `ip route`), not the file content.
---
## journalctl -- `--since boot` Is Invalid; Use `-b`; Test Stubs Must Reject Invalid Arguments
**Symptom**: the finish script's journal capture failed on the instance with `Failed to parse timestamp: boot` (DR-1, 2026-12-11), while its unit tests were green.
**Root cause**: `--since` takes a timestamp, not the word `boot`. The current boot is selected with `-b`. The test stub for `journalctl` accepted any arguments and returned canned output, so the invalid form was never rejected.
❌ INCORRECT: `journalctl --since boot -u <unit>`, and a stub that is `exit 0` for any argv.
✅ CORRECT: `journalctl -b -u <unit>` (or `--since "<real timestamp>"`), and a stub that validates its arguments like the real tool: exit non-zero with the real error text for `--since boot`.
**Rule**: a stub of an external CLI must fail on the argument forms the real tool rejects; a stub that accepts everything proves only that the script calls something.
---
## AWS Batch -- The awslogs Driver Needs logs:CreateLogStream / PutLogEvents on the Execution Role
**Symptom**: a Batch job succeeds and exits 0, but its CloudWatch log group is empty. CloudTrail shows `AccessDenied` on `CreateLogStream` / `PutLogEvents` with "no identity-based policy allows" (DR-1 F6, 2026-12-11).
**Root cause**: the awslogs log driver writes with the job's execution role, not the job role. Without those two actions on the job's log group, the container still runs and exits normally; only the logs are lost.
❌ INCORRECT: treat a green job and exit code 0 as proof the logging is wired.
✅ CORRECT: grant `logs:CreateLogStream` and `logs:PutLogEvents` on the job's log group ARN (`...:log-group:<name>:*`) to the execution role, and after the first job check that a log stream exists (`aws logs describe-log-streams`).
**Rule**: an empty log group after a successful job is a permissions symptom, not "no output". Verify a log stream exists after the first run of any new Batch job definition.
---
## Render Batch job -- GeoTIFF Export OOM: Delaunay Cost Scales with INPUT Points, Not Output Grid; Upload Before Exiting on Failure
**Symptom**: contact #10 (2026-12-13) render job SIGKILLed (exit 137) in `visualize_nasa.py` right after "True Color PNG written" (that product was the I1/I2/I3 composite, now `false_color`) / "exporting GeoTIFF", on a 16 GiB / 8 vCPU job. The PNG step took 13 s and succeeded, but nothing reached S3 (`products/` empty, no `ProductsWritten`).
**Root cause**: `GeoTIFFExporter.export_nasa` built a `LinearNDInterpolator` (qhull Delaunay) on EVERY valid swath pixel: 3 I-band granules (6400 x 1536 each) = ~29.5 M points. Measured on scipy 1.13 (the image pin): ~650-750 B per point for the triangulation alone (0.5 M pts = 389 MiB peak, 1 M = 791 MiB, 2 M = 1.5 GiB, 4 M = 2.5 GiB), so ~19-22 GiB > 16 GiB. The strip-wise grid evaluation and the "bound memory" comment only limited the OUTPUT side (the wide polar bbox is only 15171 x 4145 = 63 M px = 755 MiB for 3 float32 bands). Separately, `render_entrypoint.sh` did `exit $RENDER_RC` before the S3 sync, so the finished PNG died with the container.
INCORRECT: triangulate all valid pixels and "bound memory" by evaluating the grid in strips; `python3 render.py || exit $rc` before uploading `/tmp/output`.
CORRECT: thin the swath to `MAX_TRIANGULATION_POINTS` (3 M, ~2 GiB) with a uniform stride BEFORE building the interpolator (keep first/last row and column so the extent is preserved); cap the output grid (`MAX_GRID_PIXELS`) and write rows straight into rasterio windows (`dst.write(strip, window=...)`) instead of holding the grid; write to `<name>.tif.part` and `os.replace` on success; save the PNG sidecar JSON BEFORE the GeoTIFF step; in the entrypoint, on a non-zero renderer exit upload what is finished (`salvage_and_exit`), then exit with the ORIGINAL code so the job still fails and `VisualizationFailed` fires.
**Why**: an OOM kill is SIGKILL: no Python `except` runs, but the parent bash survives (the log shows "37 Killed python3 ..." then the entrypoint's own exit), so the shell is the only place that can still flush `/tmp/output`. A best-effort `try/except` around the export cannot protect against a kill.
**Rule**: estimate memory from the input point count for any Delaunay / kd-tree / interpolation step (measure ~700 B/point for qhull), not from the output size; and in a container entrypoint, upload finished artefacts on the failure path before exiting. Test it: spy on the `LinearNDInterpolator` constructor with a wide high-latitude swath and assert the point count, and run the real entrypoint under bash with stub `aws`/`python3` (`tests/test_render_entrypoint.py`).


## CSPP SDR -- Geo Controllers SIGKILLed Under Parallelism; a Green Aggregation Job Hides Lost Granules

**Symptom**: Contact #10 (2026-12-13): the aggregation Batch job ended SUCCEEDED / exit 0, but `cspp_sdr.log` shows `ProSdrViirsGeoController.exe failed ... CalledProcessError(-9, ...)` for 5 of 8 granules ("0 out of 26 products produced") and the final line `8 out of 8 granules processed, 3 successfully`. `describe-jobs` carried `reason: "OutOfMemoryError: Container killed due to memory usage"` on a SUCCEEDED job. The render then covered only 3 granules.

**Incorrect pattern (❌)**:
```bash
viirs_sdr.sh --work-dir "$WORK_DIR/sdr" -p 4 "$VIIRS_RDR" >> "$CSPP_LOG" 2>&1   # 4 concurrent controllers
# job status / exit code treated as proof the granules were produced
```

**Correct pattern (✅)**:
```bash
viirs_sdr.sh --work-dir "$WORK_DIR/sdr" -p 2 "$VIIRS_RDR" >> "$CSPP_LOG" 2>&1   # ~6 GiB margin in 16 GiB
# then parse the LAST "N out of M granules processed, K successfully" line,
# upload logs/sdr_status.json (metadata sdrstatus=complete|partial|unknown) AFTER the SDR upload,
# and emit SDRPipeline/SdrGranulesFailed (ContactId) = M-K, best effort.
```

**Why it happens**: each geo+cal controller peaks at roughly 4-5 GiB (bound from one run, not measured). Four concurrent ones exceeded the 16384 MiB container limit and the kernel OOM killer took the children (exit -9), not the entrypoint. CSPP logs "Continuing..." and exits 0, so Batch reports SUCCEEDED. Exit codes and job status say nothing about granule counts: verify by evidence (the CSPP summary, the products). The entrypoint keeps exit 0 on a partial run on purpose: partial products are uploaded and must still be rendered; the state machine then ends FAILED (AggregationDegraded) and the alarm fires. Test stubs for `aws cloudwatch put-metric-data` must reject invalid arguments.

---

## VIIRS SDR -- uint16 Fill Codes 65528-65535 Must ALL Be Masked, Not Just 65535

**Symptom**: contact #10 (2026-12-13) product PNG has dark-red blocks, stripes along the swath edges and a red rim; M15 brightness temperature reads ~381 K (saturated at vmax 305 K) on 13-20 % of every granule.
❌ INCORRECT: `fill_mask = raw == 65535` (`sdr_reader.py`), then calibrate everything else with the radiance factors.
✅ CORRECT: `fill_mask = raw >= 65528` (65528-65535 are all fill: 65533 = bow-tie deleted pixels, 65534 = missing/lost scans, 65535 = missing).
**Why**: CSPP SDR files use a block of reserved uint16 codes. 65533 hits detector rows 0, 1, 14, 15 of every 16-row scan (316,416 px = 12.9 % of each M15 granule); 65534 marks whole lost scans (178,432 px in g3). Left unmasked they are calibrated as real radiances. Measured: 100 % of the cells above 305 K were fill codes, while valid BT was a sensible 204-281 K.
**Rule**: mask the whole reserved fill range, and use a fill-leak detector in validation: the fraction of M15 pixels above 305 K should be ~0. Test with real counts, not a single 65535 pixel.

---

## Geolocation -- Never Judge It From a Coastline Overlay Drawn by the Renderer

**Symptom**: a pass was declared "correctly placed: the coastlines line up" from the product PNG, yet the image had large artifacts and the claim had no data behind it.
❌ INCORRECT: look at the renderer's own coastline/map overlay and conclude the swath is georeferenced correctly.
✅ CORRECT: validate the GEO arrays against an independent ephemeris: the GEO nadir column (columns 1599/1600 of GMTCO, middle row of each scan) versus the onboard `SCPosition` (ECEF, per scan) sub-satellite point (contact #10: 2.0 km), and versus SGP4 from a fresh TLE (1.5 km). Also check GEO has no fill, nadir latitude is monotonic along track and longitude monotonic across track.
**Why**: the overlay and the swath are both drawn by the same renderer from the same projection, so agreement proves only that the renderer is self-consistent. A mirrored or shifted swath would still sit on its own coastlines. A stale TLE is a trap too: the committed `scripts/tle/noaa20.tle` was 201 km off 103 days after epoch.
**Rule**: a coastline overlay is never evidence of geolocation. Use the nadir-vs-`SCPosition` comparison (and a coarse GIBS mosaic check for gross errors only).

---

## Matplotlib pcolormesh -- Concatenating Granules Across a Time Gap Stretches Cells Over the Gap

**Symptom**: straight-edged steps and a "vertical smear" band between two granules in the product PNG. In contact #10 the 3 granules were joined with `np.ma.concatenate(axis=0)` although granule 1 and 2 are separated by 85 s = 557 km of missing data.
❌ INCORRECT: concatenate granules along track in file order and draw one `pcolormesh(lon, lat, band, shading="auto")`.
✅ CORRECT: draw each granule with its own `pcolormesh`, or insert a masked separator row when the along-track distance between granules exceeds a few pixel spacings, or use `shading="flat"` with explicit corners and mask cells whose corners are far apart.
**Why**: with same-shape data and coordinates `shading="auto"` is "nearest": cell corners are midpoints between neighbouring pixel centres, so the two edge rows bordering the hole are stretched ~280 km each into it. The data is fine; the gap is real missing input (contiguous granules, like g2 -> g3 at 0.7 km, show no artifact).
**Rule**: before joining granules, compare the nadir distance between consecutive granule edges with the pixel spacing (0.74 km M-band); a larger value means a gap and the granules must not share a mesh.

## Matplotlib imshow + extent -- Misplaces a Curved Swath; Use Per-Pixel Geometry (and Union the Band Masks)

**Symptom**: the "True Color" PNG (really the I1/I2/I3 false colour, see the labelling section below) of a swath is an axis-aligned rectangle (contact #10: ~54-61N, 3-48E) while the thermal (pcolormesh) is correctly curved. Colour seams and stripes on top.
❌ INCORRECT: `ax.imshow(rgb, extent=[lon_min, lon_max, lat_min, lat_max])` for swath data. imshow maps the array linearly into the box and ignores per-pixel lat/lon, so every pixel not on the box axes is misplaced.
✅ CORRECT: place each pixel by its own lat/lon: bin to a regular lat/lon grid in bounded chunks (cell >= source pixel, <= 16 M cells), leave empty cells alpha 0 (so time gaps and swath edges stay empty), then imshow that RGBA grid (`_resample_rgb_to_latlon_grid`). A per-pixel RGB pcolormesh of ~29 M I-band cells is too heavy.
**Related causes found on contact #10**: (1) per-band masks differ (any-band-masked 32.9 % vs all-bands-masked 30.0 % of granule 0) and each band was zero-filled alone, so a pixel valid in 1-2 bands showed as a saturated colour: draw a pixel only if R, G and B are all valid (union mask, NaN, applied before the stretch); (2) `destripe` assumed 16 detectors (I-bands have 32; M-bands 16) and subtracted the whole per-column median then clipped at 0 (mean 0.437 -> 0.055, 35 % of pixels forced to 0): subtract only the detector's bias relative to the other detectors.
**Night granules**: reflective I-band files of a `100% night` granule are ~33 KB all-fill with `ReflectanceFactors` = -999.3; detect via `N_Granule_Status` / factors and skip the granule (and its GEO) before reading, not as an error.

## Matplotlib pcolormesh -- Needs FINITE Coordinates; Masking Them Does Not Help (Drop the Rows, Split the Mesh)
**Symptom**: `ValueError: x and y arguments to pcolormesh cannot have non-finite values or be of type numpy.ma.MaskedArray with masked values`; the thermal product failed only once all granules were present (contact #10, 8 granules).
**Measured**: GMTCO of granules 2 and 6 carry a whole fill scan at the tail (last 16 M-band rows = 1 scan, all 3200 columns < -900; GITCO: last 32 rows). The other 6 granules have no fill. Fill is whole scans, never swath-edge pixels.
❌ INCORRECT: `np.ma.masked_where(invalid, lat)` before `pcolormesh` (masked coordinate arrays are rejected too), or filling the coordinates (the mesh would stretch cells over the hole).
✅ CORRECT: drop rows with any non-finite lat/lon and draw each valid run as its own `pcolormesh` (`_split_at_invalid_rows`, on top of the time-gap split); NaN data cells are fine, NaN coordinates are not.
**Rule**: a test for this must use a Axes whose `pcolormesh` enforces the real rule (finite, unmasked coordinates); a bare MagicMock accepts anything.

## Metrics That Count a Prefix Count Stale Objects (and "Partial Success" Is a False Success)
**Symptom**: render job 321f3650 published `ProductsWritten count=6` for 3 new files and exited 0 although thermal failed ("1 succeeded, 1 failed ... exit 0 (partial success)").
❌ INCORRECT: `aws s3 ls <prefix> --recursive | wc -l` as the number of products written; exit 0 when only some requested products were made.
✅ CORRECT: count the files of THIS run (the local output dir that was just synced); exit non-zero when any requested product failed, AFTER uploading the ones that succeeded; move the failed product's files of earlier runs to `superseded/<UTC timestamp>/` (copy + remove, nothing lost) so they are not presented as current.
**Note**: the supersede step needs `s3:DeleteObject` on `products/*` of the bucket in use. The render job role has it on the pipeline bucket but NOT on the sync bucket (`iam.tf`, "no DeleteObject"): without it the copy succeeds and the stale file stays current (logged as ERROR).
**Rule**: a metric must be computed from what the job itself produced, never from a listing of a shared prefix; a job that did not produce every requested product must fail.

## Swath Edge Straightness Is Not Evidence of a Renderer Cut
Contact #10 (I1/I2/I3 false colour at the time): east edge near-vertical at ~46E, west edge curved. Measured on GITCO: column 0 (east) stays within 45.97-46.96E over 41.9-61.5N while column 6399 (west) moves 3-11 deg per granule; the renderer grid's opaque extent equals the GEO extent within one cell (<= 0.025 deg) for every granule. It is real geometry; the south edge is the first scan line of the first granule. Compare drawn extent with GEO extent per granule before suspecting the renderer (see tests/test_render_swath_edges.py).
## Label a Composite by Its Bands: I1/I2/I3 Is False Colour, True Colour Is M5/M4/M3
**Symptom**: the NASA-branch product `viirs_nasa_true_color_*` was shown and described as true colour, but it was built from I1 (0.64), I2 (0.86), I3 (1.61 um): vegetation red/orange, snow and cloud differ. Found while reviewing contact #10.
❌ INCORRECT: name a composite after what it is meant to look like ("True Color") without checking the bands in the code.
✅ CORRECT: name it after its bands. I1/I2/I3 -> `False colour (I1/I2/I3)`, id `false_color`. True colour -> `True colour (M5/M4/M3)` (R 0.672, G 0.555, B 0.488 um), id `true_color`, GMTCO geolocation, SZA-normalised (`reflectance / cos(min(sza, 80))`, cut-off 85 deg), fixed stretch, `rayleigh_correction: none` recorded in the sidecar. The two ids exist side by side; `verify_pass.py` classifies `viirs_nasa_*` apart from the SatDump composites.
**Why**: I1/I2/I3 is the 375 m set people grab first, but only M3/M4/M5 sit at blue/green/red wavelengths. A wrong label survives for months because the picture looks plausible.
## A Straight Edge in the Image Can Be a Real Cloud Edge: Check Another Band Before Blaming the Renderer
**Symptom**: a sharp straight boundary in the picture looked like a renderer cut or a geolocation fault.
❌ INCORRECT: conclude from one composite (or from a coastline overlay) that the edge is an artefact.
✅ CORRECT: look at the same place in an independent band (e.g. M15 thermal, other file set): a real frontal/cloud edge shows in both; a renderer cut appears in one product only. Then compare the drawn extent with the GEO extent per granule.
**Why**: frontal cloud bands and swath/terminator limits are geometrically straight over hundreds of km; a coastline overlay drawn by the same renderer cannot arbitrate.
## Destripe on Level-Matched Data: An Additive Per-Detector Bias Does Not Work on Dark Sea
**Symptom**: after "destriping" with a per-detector additive offset, stripes stayed over dark ocean and appeared elsewhere (see `.agents/tasks/viirs-true-colour/destripe-numbers.md`, `scripts/measure_striping.py`).
❌ INCORRECT: estimate one additive bias per detector (median difference) and subtract it. Detector gains differ, so the error scales with the signal: a constant offset over-corrects dark sea and under-corrects bright land/cloud.
✅ CORRECT: match each detector's distribution to the reference one (per-detector histogram matching) on level-matched data (same scene, same bands, same quantile grid); 32 detectors for I-bands, 16 for M-bands.
**Why**: striping is mostly a gain/response difference between detectors, not a pure offset; only a distribution-level mapping removes both.
## VIIRS M-band SDR "Reflectance" Is Already Sun-Normalised: Do Not Divide by cos(SZA)
**Symptom**: the true colour (M5/M4/M3) of contact #10 is a flat white plate north of ~48N, including clear Denmark / S Finland / Baltic coast; only the south (SZA < 70) shows ground. Measured: 76 % of usable pixels clipped at 1.0 after the SZA step (raw: 1.2 %), 67-89 % over Denmark/S Sweden, 97-100 % over S Finland.
- ❌ `rho = SDR_reflectance / cos(min(sza, 80 deg))` then a fixed linear stretch + gamma: the SDR value is already the reflectance factor, so this double-corrects (x2 at SZA 60, x5.76 at SZA 80+) and every pixel above ~0.17 raw saturates.
- ✅ Use the SDR `Reflectance` as is, drop pixels past SZA 85 deg, apply a fixed piecewise-linear stretch with a soft knee (satpy / Polar2Grid `crefl_scaling`: 0,25,55,100,255 -> 0,90,140,175,255 of 255).
- How it was found (do this before trusting a normalisation): bin raw M5 by SZA for thick cold cloud (M15 BT < 235 K). It stays 0.59-0.76 median from SZA 60 to 90 deg; a rho*cos(sza) quantity would fall by x5 over that range. Clear land (BT > 270 K) rises slowly with SZA (0.08 -> 0.22, path radiance, no Rayleigh correction), never falls.
- Measure clipped fractions per stage (raw / after normalisation / after stretch) on real data before changing a stretch.

## Non-ASCII in Terraform Argument Values: Only Two Fields Are Restricted (SNS Subject Is Not One)
**Symptom**: `terraform apply` fails at creation with an invalid-character error on an IAM role `description` or an EC2 security group `description` containing an em dash, while `terraform validate` passes.
- ❌ Em/en dash, smart quotes, arrows in a `description` of `aws_iam_role` (Latin-1 range only) or `aws_security_group` (ASCII only).
- ✅ ASCII in Terraform argument values (`-`, `->`, `"`, `'`, `...`, `x`). The repo rule stays as hygiene: it is consistent and it avoids the two restricted fields.
- Verified live in this project: CodeBuild, Lambda, EventBridge, alarm descriptions, dashboards and Step Functions definitions accepted the em dash. SNS `Subject` accepts UTF-8 (no line breaks or control characters, under 100 characters): https://docs.aws.amazon.com/sns/latest/api/API_Publish.html. Do NOT claim SNS Subject must be ASCII.
- A debt test that checks only keys (not values/counts) lets the number of offenders drift silently: assert the exact offender set.
**Why**: each AWS API validates its own character set; only IAM role description and EC2 SG description are narrower than UTF-8 here.
**Process lesson**: the read-only investigation (G11) stated the SNS restriction from memory and it was wrong; the implementing agent caught it by reading the API reference. Cite restrictions from the API reference, never assume them.