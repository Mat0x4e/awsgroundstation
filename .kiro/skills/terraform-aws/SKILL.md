---
name: terraform-aws
description: Verified Terraform and AWS API facts for this project's infrastructure (infra/**, Lambdas, Batch, Step Functions, EC2, CloudWatch, CodeBuild), each found on a live run and invisible to `terraform validate`. Use when writing or reviewing Terraform, planning or applying (plan-only subagents, saved plans, provider plugin cache), or when hitting apply-time errors: non-ASCII in IAM/EC2 descriptions or SNS Subject, AWS Batch on EC2 Spot (SCP Owner tag, encrypted root volume, KMS on Spot volumes, launch template latest_version, image size, Ref:: parameters), image-baked Batch code and image rebuilds, awslogs driver permissions, Step Functions batch:submitJob.sync managed-rule IAM and propagation retry, aws_eip on multi-ENI or replaced instances, EC2 with a secondary ENI and SSM, stale stopped state after StartInstances, IMDS instance tags, CloudWatch metric-math alarm periods on sparse log-metric-filter metrics, CodeBuild output metrics.
---

# Terraform and AWS facts - protogroundstation

Project-verified learnings about AWS service behaviour and Terraform, observed on live runs.
They supplement the global AWS skills (see "Where the global skills take over"); an entry here
is kept because it was verified in this project, with the evidence. Each entry follows
symptom / incorrect / correct / why / rule. Entries are moved verbatim from the former
`.kiro/steering/aws-knowledge.md` (split decided 2026-12-16); the cross-cutting test and
verification rules stay in that steering file.

## Working rules (pointers; the steering file is authoritative)

- **Terraform apply and plan-only subagents**: the subagent contract, the approved-plan file
  procedure, the guard hook and the fresh-apply exception after a `latest_version` change are in
  `.kiro/steering/delegation-and-safety.md` ("Terraform apply: orchestrator only, with the user's
  explicit agreement"). Not repeated here. The technical cause of the exception is the entry
  "AWS Batch on EC2 Spot", gotcha 4, below.
- **Shared provider plugin cache**: never edit or delete anything under the plugin-cache folder, never
  run two `terraform init` at once, the 32-bit Terraform build runs out of memory on large plans.
  Rules in `.kiro/steering/delegation-and-safety.md` ("Terraform providers on the operator box").
- **ASCII in argument values**: see the two non-ASCII entries below (they refine each other: only IAM
  role description and EC2 security group description are narrower than UTF-8).
- **Rebuilding an image a Batch job runs**: procedure in `.kiro/skills/rebuild-image-from-branch/SKILL.md`
  (owner of the commands); the entry "AWS Batch + Image-Build CodeBuild" below keeps the reasoning.
- **Verify by evidence, not by exit code**: cross-cutting rule in `.kiro/steering/aws-knowledge.md`;
  the pass-level procedure is `.kiro/skills/validate-a-pass/SKILL.md`.

## Where the global skills take over

Generic AWS facts live in the user-level skills; this file keeps only what this project verified
that they do not say. Read them for the general case:

| Topic | Global skill | What stays here |
|---|---|---|
| IAM policy and trust behaviour | `aws-iam` | Only the project-verified `description` character sets (IAM role vs EC2 SG) |
| CloudWatch alarms (periods, M-of-N, missing data, metric math) | `aws-observability` (`references/alarms.md`) | The sparse log-metric-filter + `default_value=0` timing trap and the period rule for it |
| ECS/Fargate task definitions, awslogs driver | `aws-containers` (`references/ecs-logging-and-firelens.md`) | The same execution-role rule seen on AWS Batch, with the CloudTrail symptom |
| Step Functions Standard vs Express, `.sync` support | `aws-serverless` (`references/orchestration.md`) | The Batch `.sync` managed-rule IAM and the IAM propagation retry |
| boto3 patterns | `aws-sdk-python-usage` | Nothing duplicated |
| Costs, Spot/Ground Station pricing | `aws-billing-and-cost-management` | Ground Station rates and billing facts stay in `.kiro/skills/aws-ground-station/` |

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

## Non-ASCII in Terraform Argument Values: Only Two Fields Are Restricted (SNS Subject Is Not One)
**Symptom**: `terraform apply` fails at creation with an invalid-character error on an IAM role `description` or an EC2 security group `description` containing an em dash, while `terraform validate` passes.
- ❌ Em/en dash, smart quotes, arrows in a `description` of `aws_iam_role` (Latin-1 range only) or `aws_security_group` (ASCII only).
- ✅ ASCII in Terraform argument values (`-`, `->`, `"`, `'`, `...`, `x`). The repo rule stays as hygiene: it is consistent and it avoids the two restricted fields.
- Verified live in this project: CodeBuild, Lambda, EventBridge, alarm descriptions, dashboards and Step Functions definitions accepted the em dash. SNS `Subject` accepts UTF-8 (no line breaks or control characters, under 100 characters): https://docs.aws.amazon.com/sns/latest/api/API_Publish.html. Do NOT claim SNS Subject must be ASCII.
- A debt test that checks only keys (not values/counts) lets the number of offenders drift silently: assert the exact offender set.
**Why**: each AWS API validates its own character set; only IAM role description and EC2 SG description are narrower than UTF-8 here.
**Process lesson**: the read-only investigation (G11) stated the SNS restriction from memory and it was wrong; the implementing agent caught it by reading the API reference. Cite restrictions from the API reference, never assume them.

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

**Correction note (added in the 2026-12-16 skill split; the text above is unchanged)**: the `REPO_BRANCH` override in Fix step 2 is the form for the SDR image-build project (inline buildspec with its own `git clone`). The VIIRS render image project was later switched to CodeBuild's native GitHub source, where `--source-version <branch>` is the right override (checked 2026-12-13). The procedure of record, both forms, the 30-minute SDR push timeout and the ECR release gate live in `.kiro/skills/rebuild-image-from-branch/SKILL.md`; follow that skill for the rebuild and keep this entry for the symptom, the root cause and the cutover hazard.

---

## AWS Batch -- The awslogs Driver Needs logs:CreateLogStream / PutLogEvents on the Execution Role
**Symptom**: a Batch job succeeds and exits 0, but its CloudWatch log group is empty. CloudTrail shows `AccessDenied` on `CreateLogStream` / `PutLogEvents` with "no identity-based policy allows" (DR-1 F6, 2026-12-11).
**Root cause**: the awslogs log driver writes with the job's execution role, not the job role. Without those two actions on the job's log group, the container still runs and exits normally; only the logs are lost.
❌ INCORRECT: treat a green job and exit code 0 as proof the logging is wired.
✅ CORRECT: grant `logs:CreateLogStream` and `logs:PutLogEvents` on the job's log group ARN (`...:log-group:<name>:*`) to the execution role, and after the first job check that a log stream exists (`aws logs describe-log-streams`).
**Rule**: an empty log group after a successful job is a permissions symptom, not "no output". Verify a log stream exists after the first run of any new Batch job definition.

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

## Terraform -- aws_eip with network_interface Re-associates a Terminated Instance on Replacement
**Symptom**: after an `aws_instance` replacement, apply fails with `InvalidInstanceID: The terminated instance i-... is not in a valid state for this operation` on the `aws_eip`.
**Root cause**: an `aws_eip` that carries `network_interface` / `associate_with_private_ip` owns the association inline. On replacement the provider re-associates with the instance id held in state, which is now terminated.
❌ INCORRECT: `resource "aws_eip" "x" { network_interface = aws_instance.x.primary_network_interface_id  associate_with_private_ip = ... }`
✅ CORRECT: keep `aws_eip` as the allocation only and add `aws_eip_association` with `network_interface_id = aws_instance.x.primary_network_interface_id`, `private_ip_address` and `allow_reassociation = true`. The association is replaced with the instance and the public IP is kept.
**Rule**: never put the association inside the `aws_eip` of a replaceable instance. Adopt a live association with an `import` block, removed after the first apply.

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

## EC2 -- Instance Tags Are Not Readable From IMDS Unless instance_metadata_tags Is Enabled

**Symptom**: the receiver listener cannot learn its contact id. `curl .../latest/meta-data/tags/instance/SyncContactId` returns 404 even though `describe-tags` shows the tag. Or the tag read works on IMDSv1 but not with the IMDSv2 token.

**Root cause**: "access to tags in instance metadata" is off by default. It is an instance option (`metadata_options.instance_metadata_tags = "enabled"`), and the tag key must be IMDS-safe (no spaces or `/`). Tags written later (after launch, even on a stopped instance) show up after the next start.

❌ INCORRECT: read the contact id from a file pushed over SSM, or from an IMDS path with the option left at its default.

✅ CORRECT: `instance_metadata_tags = "enabled"` in the `aws_instance` `metadata_options` (`infra/modules/sync_pipeline/ec2.tf`); `receiver_arm` writes the tag `SyncContactId` with `ec2:CreateTags` (works on a stopped instance, IAM limited to that one key); the listener does the IMDSv2 token PUT (`/latest/api/token`, `X-aws-ec2-metadata-token-ttl-seconds`), then GETs `/latest/meta-data/tags/instance/SyncContactId` with the token. Terraform must `ignore_changes` the tag (the Lambda owns it).

**Rule**: a value set by a Lambda at runtime and read on the instance goes through a tag plus `instance_metadata_tags`, not through a file. Changing `metadata_options` is an in-place change, but check the plan: it must not replace the instance by accident.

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
- aws cloudwatch put-metric-data --namespace SDRPipeline --metric-name ProductsWritten --unit Count --value "${PRODUCT_COUNT}" --dimensions "ContactId=${CONTACT_ID}" || echo "WARNING:ProductsWritten metric publish failed (non-fatal)"
```

`put-metric-data --dimensions` takes `Key=Value`. Writing `Name=ContactId,Value=x` there (the
`get-metric-statistics` form) stores two dimensions, `Name` and `Value`, and no query or alarm on
`ContactId` matches them. Reads, `list-metrics` and alarm `Dimensions` use `Name=,Value=`.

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
