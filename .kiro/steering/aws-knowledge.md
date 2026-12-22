---
inclusion: fileMatch
fileMatchPattern: "infra/**/*.tf|infra/**/*.tfvars|buildspecs/**|scripts/**/*.py|scripts/**/*.sh|lambdas/**/*.py|tests/**/*.py|docker/**"
---

# AWS Service Knowledge - cross-cutting rules (index to the project skills)

> Split 2026-12-16 (owner decision): this file used to hold ~38 case studies (~16k tokens). The
> service- and domain-specific entries now live in three skills, moved word for word; only the rules
> that apply to every piece of code or infrastructure stay here. This file is `fileMatch` (loads when
> infra / compute / script / CI files are in context). The two always-on rules it implies (ASCII-only
> Terraform `description`/`name`/tag values; verify by product evidence, not exit code) are restated in
> `.kiro/steering/delegation-and-safety.md`, so they apply to every session regardless.

Project-local learnings about AWS behaviour, found during live pipeline runs. Supplement to the
global AWS skills (`aws-iam`, `aws-observability`, `aws-containers`, `aws-serverless`, ...).

## Cross-cutting rules (full entries below)

- **Verify by evidence, not by exit code.** A green Step Functions execution, a Batch job that exits 0,
  an empty-but-successful log group or a "partial success" is not proof the work happened. Confirm the
  artefact (products, a non-zero metric emitted AFTER the upload, fresh timestamps, a log stream that
  exists). Entries: `terraform-aws` (CodeBuild output metrics; Batch awslogs; Batch image-baked code),
  `viirs-processing` (CSPP lost granules; prefix-count metrics). Procedure: `validate-a-pass` skill.
- **Test stubs must reject invalid arguments** (entry "journalctl" below; also the `put-metric-data` stub
  in the CSPP entry).
- **Fixtures for external APIs are captured, not hand-written** (entry below).
- **A guard test must be able to fail** (entry "Test Guards" below).
- **Keep the test venv on the Lambda runtime** (entry below).
- **PowerShell + bash: the SSO token is not inherited by `bash script.sh`** (entry below).
- **put-metric-data uses `Key=Value` dimensions; an alarm that never fired is not proof it works**
  (entries "CloudWatch put-metric-data" and "Alarms" below).

## Index of the moved entries

Each line is the entry title, in the file that now holds it.

### `.kiro/skills/terraform-aws/SKILL.md` (Terraform and AWS API facts)

- IAM & EC2 - `description` fields reject non-ASCII; `terraform validate` will not catch it
- Non-ASCII in Terraform argument values: only two fields are restricted (SNS Subject is not one)
- AWS Batch on EC2 Spot - six launch-blocking gotchas found by a live canary
- AWS Batch + Image-Build CodeBuild - a container job runs image-baked code (rebuild from the branch)
- AWS Batch - the awslogs driver needs logs:CreateLogStream / PutLogEvents on the execution role
- Step Functions + `batch:submitJob.sync` - managed-rule IAM and IAM propagation retry
- `aws_eip` on a multi-ENI instance - keep `associate_with_private_ip`
- Terraform - aws_eip with network_interface re-associates a terminated instance on replacement
- EC2 with a secondary ENI gets no public IP - SSM silently never registers
- EC2 - DescribeInstances right after StartInstances can return the previous stopped state
- EC2 - instance tags are not readable from IMDS unless instance_metadata_tags is enabled
- CloudWatch - metric-math alarms over sparse log-metric-filter metrics can miss bursts with short periods
- CodeBuild - metrics that measure build output must be emitted from the buildspec

### `.kiro/skills/viirs-processing/SKILL.md` (VIIRS / CSPP / rendering)

- CSPP SDR - geo controllers SIGKILLed under parallelism; a green aggregation job hides lost granules
- VIIRS SDR - uint16 fill codes 65528-65535 must all be masked
- Geolocation - never judge it from a coastline overlay drawn by the renderer
- Matplotlib pcolormesh - concatenating granules across a time gap stretches cells over the gap
- Matplotlib imshow + extent - misplaces a curved swath; use per-pixel geometry
- Matplotlib pcolormesh - needs finite coordinates; masking them does not help
- Metrics that count a prefix count stale objects ("partial success" is a false success)
- Swath edge straightness is not evidence of a renderer cut
- Label a composite by its bands: I1/I2/I3 is false colour, true colour is M5/M4/M3
- A straight edge in the image can be a real cloud edge: check another band
- Destripe on level-matched data: an additive per-detector bias does not work on dark sea
- VIIRS M-band SDR "reflectance" is already sun-normalised: do not divide by cos(SZA)
- Render Batch job - GeoTIFF export OOM; upload before exiting on failure

### `.kiro/skills/aws-ground-station/SKILL.md` (Ground Station / DDX)

- Ground Station - demod/decode mission profile offers 0 contacts (two silent config defects)
- Ground Station dataflow endpoint streams are DTLS - the receiver must run the dataflow endpoint application
- DDX AMI - three boot traps
- DDX receiver - pin the stream NIC and the default route explicitly; allow only 4+ vCPU types
- Ground Station dataflow endpoint - security group is not the agent pattern
- systemd-networkd - drop-ins merge by file name; `eni.conf` beats a `10-` drop-in
- Amazon Linux 2023 ships Python 3.9 - PEP 604 annotations crash at import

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
## PowerShell (French locale) -- Decimals Print With a Comma; Run Long Test Scripts in Short Steps

**Symptom 1**: a metric value of 3.0 prints as `3,0` in PowerShell output and looks like two values
(3 and 0). **Symptom 2**: a long PowerShell script run through the agent tool stopped after its first
line, with no error.

**Rule**: on the French-locale operator box, PowerShell formats numbers with the current culture. Read
`3,0` as the single value 3.0. To get a stable form, ask the CLI for JSON (`--output json`) or format
with `[string]::Format([cultureinfo]::InvariantCulture, ...)`. Run multi-step tests (publish a datapoint,
wait, query, compare) as separate short commands, one step per call, and check each result before the
next; or write the logic to a script file and run it.

---
## CloudWatch put-metric-data -- `--dimensions` Shorthand Is `Key=Value`, Not `Name=,Value=`

**Symptom**: a metric exists and is non-zero, but `get-metric-statistics` and the alarm with
`Dimensions=[{Name=ContactId,Value=<id>}]` return no datapoint. `list-metrics` shows two dimensions on
the series, `[Name]=ContactId` and `[Value]=<id>`, instead of one, `[ContactId]=<id>`. Alarms on that
metric never fire.

**Root cause**: `put-metric-data --dimensions` takes `Key=Value` pairs. `Name=X,Value=Y` is read as two
dimensions named `Name` (value `X`) and `Value` (value `Y`). The read side differs:
`get-metric-statistics`, `list-metrics` and alarm definitions DO use `Name=,Value=` for a dimension.

❌ INCORRECT (stores two malformed dimensions):
```bash
aws cloudwatch put-metric-data --namespace SDRPipeline --metric-name ProductsWritten \
  --value "$N" --dimensions "Name=ContactId,Value=${CONTACT_ID}"
```
✅ CORRECT (one dimension ContactId):
```bash
aws cloudwatch put-metric-data --namespace SDRPipeline --metric-name ProductsWritten \
  --value "$N" --dimensions "ContactId=${CONTACT_ID}"
# read side keeps Name=,Value=:
aws cloudwatch get-metric-statistics ... --dimensions Name=ContactId,Value=<id>
```

**Historic malformed series** stay in CloudWatch for 15 months and do not match `SCHEMA(SDRPipeline,
ContactId)`. Check the shape with `list-metrics`, then query with both dimensions:
`--dimensions Name=Name,Value=ContactId Name=Value,Value=<id>`. Affected by the bug: `ProductsWritten`,
`VisualizationFailed` (render job), `OptDriftDetected` (SSM drift documents, `InstanceId`) and the
VIIRS visualizer Lambda. `SdrGranulesFailed` and the receiver readiness metrics were never affected.

**Guard**: `tests/test_put_metric_data_dimensions.py` scans the repo for `put-metric-data` calls that use
the `Name=...,Value=...` form.

---
## Alarms -- "Has Never Fired" Is Not Proof It Works (`notBreaching` + Mismatched Dimensions)

**Symptom**: an alarm stays `OK` for months and nobody doubts it. In fact it could never fire.

**Root cause**: with `treat_missing_data = notBreaching`, an alarm whose metric query matches no series
is `OK`, the same state as a healthy one. A publisher that writes a different dimension set than the
alarm reads (see the entry above) looks healthy forever. Here the zero-products alarm, the render
`VisualizationFailed` series and both opt-drift alarms were in this state.

❌ INCORRECT: treat a quiet alarm history as evidence the alarm works.
✅ CORRECT: for every new or changed alarm,
1. compare the dimensions in `aws cloudwatch list-metrics` for the real publisher with the dimensions
   in `describe-alarms`;
2. publish one harmless datapoint under a test id (for example `ProductsWritten=3` for
   `ContactId=alarmtest-<timestamp>`) and check that the alarm's own query, with its own dimensions and
   period, returns it;
3. confirm the alarm state stays `OK` for a harmless value. A live firing test sends the SNS email, so
   agree on it with the owner first.

**Rule**: a quiet alarm proves nothing until its data path has been tested once end to end.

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

## Tests -- External API Fixtures Must Be Captured, Not Hand-written
**Symptom**: unit tests green, but the cutover failed with `provisioning.failed` at readback: the code expected a flat stream list while the real DDX REST returns the `streamConfigs` attribute model.
❌ INCORRECT: write the fixture for an external API by hand from the shape of the config file that feeds it.
✅ CORRECT: capture the response from the real system and commit it verbatim (`tests/fixtures/ddx_rest_streamconfigs.json`); derive failure cases by mutating copies of it, and assert the old wrong shape is rejected.
**Rule**: the input shape and the readback shape of an API can differ; a hand-written fixture only proves the code agrees with the author's assumption. The cutover caught this and the unit tests could not.

---

## journalctl -- `--since boot` Is Invalid; Use `-b`; Test Stubs Must Reject Invalid Arguments
**Symptom**: the finish script's journal capture failed on the instance with `Failed to parse timestamp: boot` (DR-1, 2026-12-11), while its unit tests were green.
**Root cause**: `--since` takes a timestamp, not the word `boot`. The current boot is selected with `-b`. The test stub for `journalctl` accepted any arguments and returned canned output, so the invalid form was never rejected.
❌ INCORRECT: `journalctl --since boot -u <unit>`, and a stub that is `exit 0` for any argv.
✅ CORRECT: `journalctl -b -u <unit>` (or `--since "<real timestamp>"`), and a stub that validates its arguments like the real tool: exit non-zero with the real error text for `--since boot`.
**Rule**: a stub of an external CLI must fail on the argument forms the real tool rejects; a stub that accepts everything proves only that the script calls something.

## GeoTIFF swath export (export_nasa): LinearNDInterpolator fills the convex hull

- Symptom: thermal GeoTIFF has valid cells in straight-edged wedges outside the real swath (contact #11: 13 M cells, 20 percent of valid; #10 17 percent) while the PNG (per-pixel pcolormesh) is clean.
- Cause: scipy LinearNDInterpolator returns a value everywhere inside the convex hull of the input points; a polar swath is a curved band, so the concave side is filled with fabricated values. nodata=NaN only covered cells outside the hull.
- Fix: export_nasa bins the valid input pixels on the output grid and masks each strip with the morphological closing of that footprint (radius from the neighbour pixel spacing, so it follows the OOM thinning stride). Cost: 1 B per output cell. Never drop the mask when changing the interpolation.
- Check with .agents/tasks/geotiff-swath/measure_swath_leak.py (cells finite in the TIF but not near any real pixel): after fix 958 (#11) and 1170 (#10) of ~53 M.

## Aggregation -- Numbered Chunk Directories Must Be Sorted With `sort -V`

**Symptom**: RDR holds more entries than unique granule IDs (12 entries / 8 unique on contacts #5 and #6, 13 / 9 on #7). CSPP logs `SDR_PREREQ_ABSENT`, Geo and Cal controller failures (rc -11 segfault, rc -9 SIGKILL). Only 1 of 8 granules calibrates, the opening granules are lost, and the loss looks like geometry or RF.
**Root cause**: the aggregation concatenated `chunk_N` directories in plain lexicographic order (`chunk_1, chunk_10, chunk_11, ..., chunk_2`). The CADU stream reached RT-STPS out of time order, so the RDR carried duplicated and misordered granules.
INCORRECT: `ls -d chunk_* | sort` (or an unsorted glob) when joining numbered chunk directories.
CORRECT: `ls -d chunk_* | sort -V` (natural order). Fixed in PR #46 (merge 48895a3).
**Measured after the fix** (reprocess 2026-12-21): RDR 8/8/0 (entries/unique/duplicated) on #5 and #6, 9/9/0 on #7; calibrated granules 1 of 8 -> 8 of 8 (#5, #6) and 0 of 9 -> 9 of 9 (#7). Evidence: `.agents/tasks/sortv/pass5.md`, `pass6.md`, `pass7.md`.
**Rule**: sort numbered names with `sort -V`. When a pass loses its first granules, count RDR entries against unique granule IDs before concluding the cause is geometry. A cause marked "not proven" for several passes deserves a duplicate check on the inputs. This is a different mechanism from the sync opening-granule loss (diary gap above `Stage1GapLength = 30 s`, SGP4 Stage 2 fill fails): see `docs/CONTACTS.md` "Opening-granule loss: two mechanisms".