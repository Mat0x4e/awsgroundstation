# Testing a Paid Contact Before It Happens: Dry Runs, Canaries and What They Missed

A satellite contact cannot be repeated on demand. A contact at Stockholm 1 costs about $10 per minute, so a failed pass costs roughly $110-130, and the first two synchronous contacts failed. Contact 8 failed on configuration faults that a dry run had not seen. Contact 9 failed on a design fault that a dry run could not see. This article records what each contact showed, the testing rules, the techniques that exercise the receiver without a satellite, and what no test reaches before a paid contact.

This is Part 9. [Part 7](./article-7-well-architected.md) covers the architecture principles and [Part 8](./article-8-synchronous-reception.md) the synchronous path under test.

## Two failed contacts

| | Contact 8 (2026-11-22) | Contact 9 (2026-11-26) |
|---|---|---|
| Result | `FAILED`, no data | `FAILED`, no frames |
| Error message | missing permissions for network interfaces | empty |
| Cause | three configuration faults | missing session layer (design fault) |
| Caught by | contact error, CloudTrail, instance state reason | raw capture on the receiver |

Contact 8 exposed three independent faults. The endpoint group's role lacked EC2 network interface permissions. The receiver could not start, because its root volume uses a customer-managed key and the Lambda role could not create the KMS grant EC2 needs. The security group followed the agent pattern, not the dataflow endpoint pattern.

Contact 9 confirmed the three fixes live, but all 946 packets were DTLS 1.2 ClientHellos. The receiver ran a plain UDP socket and never answered, so no frames were sent.

## Rule 1: a dry run mirrors live conditions

The dry run before contact 8 used operator credentials, which have KMS access, so the Lambda's missing permission was invisible. The resulting rule:

- A dry run uses the same triggers, principals, starting state (instance stopped) and network path as the live contact.
- Every deviation is listed beforehand, with how it is validated otherwise.
- A deviation with no validation is stated as a risk before booking.

The rebuilt receiver's table is the reference.

| Deviation from live | Validated by | Residual |
|---|---|---|
| No Ground Station peer; DTLS probed with a replayed ClientHello | replay from the receiver subnet | full handshake, client behaviour |
| No DDX framing inside DTLS | none available | what DDX emits |
| Synthetic VITA-49 injected locally | flag variants, AWS reference formula | real layout |
| Events as direct invocations | input shape derived from the rule, `test-event-pattern` | none material |
| Real principals, role, KMS, security group, start state | identical to live | none |

The first three rows are the ceiling of the method: the receiver is ready and the chain behind DDX works, but Ground Station and DDX agreeing is not shown.

![Dry run harness](./diagrams/out/article-9-dry-run-harness.png)

**Fig 1** - The harness. The real `receiver_arm` Lambda starts the receiver, the canary replays a handshake, Run Command injects datagrams, and the real finish state machine runs.

## Techniques without a satellite

**Network canary.** A temporary Lambda in the receiver subnet, with the receiver's security group, sends datagrams to it. 100 datagrams of 1000 bytes produced 100 received packets; with the `vita49` option the frame file matched the expected 97200 payload bytes.

**DTLS replay.** The plain canary could not detect contact 9's fault. The `dtls_replay` mode sends the recorded 143-byte ClientHello; a HelloVerifyRequest or ServerHello passes, anything else fails.

**Loopback injection.** A sender script injects VITA-49 variants (header flags, trailer, context packet, truncated packet) at the loopback port where DDX forwards decrypted datagrams.

**IAM policy simulation.** The roles were checked with `simulate-principal-policy` (seven EC2 actions) and `simulate-custom-policy` (KMS). The simulator evaluates identity policies only; the KMS path was proven live.

**Revert-checked unit tests.** Every test must fail if the code it covers is reverted.

## Findings the cutover added

Three findings surfaced at the 2026-12-11 cutover that unit tests had not.

| Finding | Symptom | Fix |
|---|---|---|
| F1 DDX REST shape | provisioning failed at readback | parse the attribute model; fixture captured from the real system |
| F2 EIP association | `InvalidInstanceID` on instance replacement | separate association resource |
| F3 networkd ordering | health check C6 found a default route on `eth1` | drop-in renamed to sort after the generated file |

F1 is a fixture lesson: the fixture was written from the shape of the input, so the tests proved agreement with an assumption. External API fixtures are now captured from the real system and committed verbatim.

F2 and F3 are ordering problems that appear only on a real apply and a real boot.

## Findings the dry run added
The 2026-12-11 dry run found defects in evidence and observability, not in capture.
- Journals were empty: `journalctl --since boot` is invalid, and the test stub accepted any argument.
- Aggregation logs never reached CloudWatch: the shared Batch execution role lacked log-stream permissions on both delivery paths.
- Alarm mails were filed in a low-priority folder. An alarm nobody sees before AOS protects nothing.

Measured: cold start to ready in about 89 s against the 600 s pre-pass; a replayed ClientHello answered in about 5 ms, with a closed-port control that got no reply.

## What the first real contact settled
The first DDX contact (December 2026) validated the acknowledged residuals: handshake, DDX framing, payload layout and sustained rate. It then showed one false-success pattern at two layers.

- **Render.** The job was killed out of memory on a wide high-latitude swath, and the state machine still reported success, because it only dispatches the render. A later render job counted every object under a prefix, stale files included (6 reported for 3 written). It now counts its own uploads and exits non-zero when a product fails, and stale files move to a `superseded` prefix.
- **Aggregation.** ECS recorded an out-of-memory kill, CSPP produced 3 of 8 granules, and the Batch job ended `SUCCEEDED`. Four parallel geolocation processes did not fit in 16 GiB. The fix: two processes, 30 GiB jobs on the same instance type (no cost change), a granule count parsed from CSPP's summary, and state machines that fail closed: partial products are rendered, an alert is sent and the execution ends `FAILED`.

The RDR was stored in S3, so re-running aggregation recovered 8 of 8 granules. No second paid contact was needed.

## A retracted claim, and how geolocation was verified
An early entry called the imagery correctly geolocated because of the coastline overlay. The renderer draws that overlay independently of the data, so it proves nothing, and the claim was retracted. Geolocation was then checked against data: the nadir column of the geolocation files lay within 2.0 km of the spacecraft's onboard ephemeris and within 1.5 km of SGP4 with a fresh TLE.

The artifacts were reader and renderer faults: fill codes for bow-tie deletion and missing scans left unmasked, granules joined across a real 557 km gap, metadata read from the wrong HDF5 location, true colour drawn over a bounding box, and non-finite coordinates at fill scans. Each fix has tests that fail on the old code.

## Check another band before blaming the renderer
A straight diagonal edge in the true colour image looked like an artifact. It was present in the raw reflectances and in the thermal band at the same swath position: a real cold cloud edge. The "True Color" product was in fact an I1/I2/I3 false colour; it is being relabelled and a real M-band true colour is in progress.

## Four more cases where the tests passed and the product was wrong

Each case below has the same shape: every check ran green, and a check that did not exist would have caught the fault. The figures are examples (orders of magnitude), not a record of a pass.

### Example: a GeoTIFF footprint that the PNG did not show

- **Symptom.** Published GeoTIFFs held straight-edged wedges of values 160 to 250 km from any real pixel, about 17 to 20 % of the valid area (example).
- **Cause.** The export interpolated with `LinearNDInterpolator` over the bounding-box grid. That fills the convex hull of a curved polar swath, and no footprint mask was applied. The PNG of the same render was correct, because it draws per pixel with `pcolormesh`. The two outputs never shared a footprint definition, so nobody looking at the PNG saw the fault.
- **How it was found.** By comparing against an independent renderer (Polar2Grid), then confirming against the GEO footprint.
- **Fix.** The raster is set to nodata outside a morphological closing of the binned input pixels. Cells outside the footprint dropped to under 0.003 %.
- **Test that guards it.** A concave synthetic swath, full and thinned, that fails on the old exporter (`tests/test_geotiff_exporter.py`).

### Example: a buildspec that no check parsed

- **Symptom.** CodeBuild failed in `DOWNLOAD_SOURCE` with `YAML_FILE_ERROR`: `Expected Commands[0] to be of string type`.
- **Cause.** An unquoted command containing `: ` (an `echo "...empty: set..."`) is read by YAML as a mapping, not a string. The buildspec is an inline heredoc in Terraform, so `terraform validate`, Checkov and the unit tests never parsed it.
- **Fix.** Quote the command.
- **Test that guards it.** `tests/test_inline_buildspec_yaml.py` parses every inline buildspec under `infra/modules` and asserts that each command is a string.

### Example: a degenerate-output gate that read one band

- **Symptom.** A gate meant to reject constant image products rejected a valid three-band product.
- **Cause.** The gate read the GeoTIFF through GDAL's XYZ driver, which exports band 1 only. The gate exists because a Polar2Grid composite (`night_microphysics`) produced constant red and green channels in a non-empty file. A check on one band cannot see either case correctly.
- **Fix.** The gate checks every band (`gdal_translate -b N`). It is part of the Polar2Grid trial render script, not of the production path.
- **Test that guards it.** A multi-band input where only one band is constant (`tests/test_p2g_render.py`).

### Example: the alarm that could not fire
- **Symptom.** No alarm ever fired for zero products written, for a failed visualization in the render job, or for optimizer drift. Each alarm showed `OK` in the console.
- **Cause.** The metric publishers called `put-metric-data` with `Name=X,Value=Y`. That form belongs to the read side (`get-metric-statistics`, alarm dimensions). On the publish side the CLI wants `X=Y`, so it stored two dimensions, one called `Name` and one called `Value`. The series (`ProductsWritten` and `VisualizationFailed` with `SDRPipeline` and `ContactId`; `OptDriftDetected` with `InstanceId`) never matched the dimension set the alarms queried. The alarms treat missing data as not breaching, so a series that never matches reads as healthy. Every publish call succeeded, and the alarm states agreed with the unit tests.
- **Fix.** Publishers use `X=Y`. The zero-products alarm is now a Metrics Insights query, `MIN` over `SCHEMA(SDRPipeline, ContactId)` with a period of 300 seconds, so it covers every contact without naming one. A new alarm covers `MAX(VisualizationFailed)`. Both alarms carry OK actions, so the owner receives a recovery email when the system returns to normal.
- **Tests that guard it.** `tests/test_put_metric_data_dimensions.py` scans the repository and fails on a `put-metric-data` call in the `Name=,Value=` form. A data-path test of the alarms publishes one harmless datapoint under a test id, then runs the alarm's own query with the alarm's own dimensions and checks that it returns the point. The alarm stays `OK`. Two live firing tests confirm end-to-end behaviour: the first (2026-12-22) confirmed ALARM in about 80 s; the second (2026-12-29, period 300) confirmed ALARM in under 1 min, no second notification for a repeat event inside the red window, and recovery emails from the OK actions in about 25 min.

### Example: the check that printed success and failed on its next line

- **Symptom.** An SSM drift-check document ran six times over a week (2026-12-11 to 2026-12-18) and
  `describe-association-executions` showed `Success` every time. The `OptDriftDetected` metric had no
  datapoints for any of those dates. The alarm stayed `OK`. The check was doing nothing.
- **Cause.** The receiver instance uses IMDSv2 (`http_tokens = required`). The document called IMDS
  with a plain `curl` and no token, which returned a 401 and an empty body. The script used the empty
  string as `INSTANCE_ID` and `REGION` without checking them, so the CloudWatch endpoint became
  `https://monitoring..amazonaws.com` (empty region in the URL). The `put-metric-data` call failed with
  `Invalid endpoint`. The script then printed its own success message -- the check was of its own logic,
  not of whether the publish had succeeded. The document's exit code was 0, the association recorded
  `Success`, and nothing was written to CloudWatch. No alarm fired because the alarm's
  `treat_missing_data = notBreaching` treats an absent metric as healthy.
- **What "Association Success" means here.** State Manager records a successful execution when it has
  dispatched the command and the SSM agent reported success. If the instance is stopped, the execution
  shows `Success` with an empty `ResourceCountByStatus` -- zero targets reached. The only evidence
  that the check actually ran and published is a `list-command-invocations` entry with `Status: Success`
  AND a CloudWatch datapoint at the same time. Both are required.
- **Fix.** The SSM document was updated with a two-step IMDSv2 token fetch (PUT to
  `/latest/api/token`, then GET with `X-aws-ec2-metadata-token:`), immediate empty-value guards on
  `INSTANCE_ID` and `REGION` that exit non-zero, and an explicit check of the `put-metric-data` exit
  code. First successful run: 2026-12-29, command `fb209ef4-...`, output "Receiver scripts, units and
  saved stream intact -- no drift", datapoint 0.0 in CloudWatch at 15:24Z.
- **Evaluation-range lesson (observed in the same test session).** After a zero `ProductsWritten` was
  published, the alarm fired in about 40 s (period 300). A second zero published 10 minutes later, while
  the alarm was already in ALARM, produced no second SNS email. CloudWatch alarms act on state
  transitions, not on repeated breaches; the alarm was already in the right state. Recovery happened
  about 25 min after the first zero and about 16 min after the second, with an OK email from the new OK
  action. "Still in ALARM" does not mean "still failing" within that window -- check the datapoints.
- **Test that guards the IMDSv2 fix.** The SSM document is rendered from a Terraform template
  (`*.tftpl`); a render test (`tests/test_ssm_drift_check_render.py`) confirms the token fetch and the
  empty-value guards are present and have the correct form.

[retour d'expérience] Ces deux cas ont été découverts lors d'un test de tir en conditions réelles le 2026-12-29 : le document SSM avait échoué silencieusement pendant six exécutions consécutives sans qu'aucune alarme ne se déclenche, précisément parce que le check ne pouvait pas publier la métrique qu'il était censé surveiller.

## Status
The first DDX contact delivered a full pass after reprocessing from the stored RDR. The imagery fixes are merged. True colour is in progress.
## Sources in the repository

- `docs/LESSONS_SYNC_FIRST_CONTACTS.md`
- `docs/SYNC_DRY_RUN.md` (deviation table, run log)
- `docs/CONTACTS.md` (contacts 8 to 10)
- `.kiro/specs/sync-receiver-ddx/tasks.md` (cutover findings, decisions on the spec gaps)
- `.kiro/specs/sync-receiver-ddx/design.md` (section 9, properties P1-P5)
- `.kiro/skills/terraform-aws/SKILL.md` (stale state), `.kiro/skills/aws-ground-station/SKILL.md` (DTLS) and `.kiro/steering/aws-knowledge.md` (fixtures)
- `articles/diagrams/article-9-dry-run-harness.yaml`
