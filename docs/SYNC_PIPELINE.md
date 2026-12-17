# Synchronous pipeline — live demod/decode reception

A second, independent reception path for NOAA-20, alongside the DigIF pipeline described
in [`ARCHITECTURE.md`](ARCHITECTURE.md). Flown twice (contacts #8 and #9, both FAILED); no frame delivered yet.

> **2026-11-26: receiver redesign (supersedes the receiver description below).** Contacts #8 and #9 failed; #9 showed that a dataflow endpoint stream is DTLS and the receiver must run the AWS dataflow endpoint application (DDX). The rebuilt receiver is specified in [`.kiro/specs/sync-receiver-ddx`](../.kiro/specs/sync-receiver-ddx/design.md) (requirements and design; implementation not started). Statements below about the listener on UDP :55888, arming by SSM at PREPASS, hand-installed `/opt/scripts`, a plain-UDP canary and the unverified packet layout as the only open risk are **superseded by that spec** and kept as history. What stays valid: the shared aggregation chain, the mission profile, the DFEG and its fixed ENI, the buckets and the state machine shape.
>
> **2026-11-19: the sync mission profile now gets contacts offered** (21-34 per onboarded station over
> 7 days). Until then it got 0 on every station because of two config defects: the
> `DataflowEndpointConfig` lacked `dataflowEndpointRegion`, and the demod/decode `unvalidatedJSON`
> strings were re-serialised by `jsonencode` (keys sorted). Both fixed in `groundstation.tf` (JSON now in
> `files/`). Investigation and trials: `.kiro/skills/aws-ground-station/references/sync-and-digital-twin.md`.

This documents the design as built, consolidated from the header comments across
[`infra/modules/sync_pipeline/`](../infra/modules/sync_pipeline/),
[`lambdas/receiver_arm/`](../lambdas/receiver_arm/) and `scripts/sync_receiver_*`.

## Why a second pipeline

The existing pipeline receives **DigIF** — raw digitized RF, undemodulated. That is why
one 10-minute contact is ~43 GB: DigIF ships roughly 30× the actual demodulated bitstream
(see `ARCHITECTURE.md`'s cost table). AWS Ground Station can instead demodulate and
FEC-decode on the antenna side and deliver the much smaller decoded-frame stream live,
during the contact — `AntennaDownlinkDemodDecodeConfig`. This pipeline exercises that
path: a dedicated mission profile, a receiver EC2 that the decoded stream is delivered
to over UDP in real time, and a much shorter post-contact chain (no S3 chunk fan-out,
because there's nothing to fan out). From the frames in S3 onwards it shares the async
pipeline's chain (see "Shared chain" below).

**Separate up to the frames, shared after them.** The reception side is its own: mission
profile, dataflow endpoint, receiver EC2, EventBridge rules (filtered on its profile), Step
Functions state machine, IAM roles, output bucket and alarms. From the frames in S3 onwards it
uses the async pipeline's components: the Batch aggregation job and SDR image, the CSPP assets in
the SDR bucket, and the visualization Lambda and render job (architecture principle "converge
early, mutualize the rest", [`ARCHITECTURE.md`](ARCHITECTURE.md#architecture-principle-converge-early-mutualize-the-rest)).

## Architecture

Data flow during a sync contact (source: [`diagrams/sync-contact-dataflow.yaml`](diagrams/sync-contact-dataflow.yaml)):

![Sync contact data flow](diagrams/out/sync-contact-dataflow.png)

Step-by-step sequence of the rebuilt receiver (target state, **applied 2026-12-11 (receiver i-01c2d0e58332a7217), dry run pending** (earlier state: implemented, not applied); design: [spec section 2.2](../.kiro/specs/sync-receiver-ddx/design.md)). DDX terminates DTLS on `eth1:55888` and sends plain UDP to the listener service on `127.0.0.1:50000`; the listener starts at boot, so nothing is armed per contact. `receiver_arm` tags the contact id, starts the instance and verifies readiness (read-only health script, checks C1 to C7). A `FAILED` or `AWS_FAILED` contact runs the same state machine with `outcome=failed`: finish uploads evidence, the instance stops, SNS notifies, and aggregation is skipped.

```mermaid
sequenceDiagram
    autonumber
    participant GS as Ground Station
    participant EB as EventBridge
    participant ARM as receiver_arm Lambda
    participant EC2 as Receiver EC2<br/>(DDX + listener service)
    participant SFN as Step Functions
    participant S3 as Sync bucket
    participant AGG as Batch aggregation (shared)

    Note over GS,EB: T-600 s PREPASS
    GS->>EB: contactStatus = PREPASS
    EB->>ARM: invoke (contact id)
    ARM->>EC2: CreateTags SyncContactId (works while stopped)
    ARM->>EC2: StartInstances, wait running
    Note over EC2: boot: DDX starts with the saved stream (eth1:55888 to lo:50000),<br/>listener binds 127.0.0.1:50000, reads the tag via IMDS
    ARM->>EC2: wait SSM Online, SSM: sync_receiver_health.sh (read-only)
    EC2-->>ARM: JSON checks C1..C7
    ARM->>ARM: metrics ReceiverReadyFailure / DdxReadyFailure / ListenerReadyFailure
    Note over GS,EC2: AOS
    GS->>EC2: DTLS to the dataflow ENI, port 55888
    EC2->>EC2: DDX decrypts, UDP to lo:50000, listener writes the spool
    alt contact COMPLETED
        GS->>EB: COMPLETED
        EB->>SFN: start (outcome=completed)
        SFN->>EC2: SSM sync_receiver_finish.sh (rotate, evidence, raw, cadu)
        EC2->>S3: evidence/, raw/, cadu/
        SFN->>EC2: StopInstances
        SFN->>AGG: aggregation (RTSTPS=on, CADU_PREFIX=cadu, PN_ENCODED=true), then visualization
    else contact FAILED or AWS_FAILED
        GS->>EB: FAILED
        EB->>SFN: start (outcome=failed)
        SFN->>EC2: SSM sync_receiver_finish.sh (evidence, raw, cadu if any)
        EC2->>S3: evidence/, raw/
        SFN->>EC2: StopInstances
        SFN->>SFN: SNS notify with the evidence prefix, end (no aggregation)
    end
```

**Superseded sequence (history, pre-DDX receiver, flown on contacts #8 and #9).** Arming by SSM at PREPASS and a plain-UDP listener on :55888; replaced by the sequence above.

```mermaid
sequenceDiagram
    autonumber
    participant GS as Ground Station<br/>(demod/decode)
    participant EB as EventBridge
    participant ARM as receiver_arm Lambda
    participant EC2 as Receiver EC2
    participant SFN as Step Functions
    Note over GS: T-600s PREPASS
    GS->>EB: contactStatus = PREPASS
    EB->>ARM: invoke directly
    ARM->>EC2: start instance, wait running + SSM Online
    ARM->>EC2: SSM: sync_receiver_arm.sh (nohup UDP listener)
    GS->>EC2: UncodedFrames over UDP on :55888 (this was in fact DTLS: fault 5)
    GS->>EB: contactStatus = COMPLETED
    EB->>SFN: StartExecution
    SFN->>EC2: SSM: sync_receiver_finish.sh (stop listener, upload)
```

> **Shared chain (2026-11-20).** Following the architecture principle "converge early,
> mutualize the rest" ([`ARCHITECTURE.md`](ARCHITECTURE.md#architecture-principle-converge-early-mutualize-the-rest)),
> the sync path joins the async one at the frames in S3: the receiver only captures and
> uploads, and the **same** aggregation Batch job, image, CSPP assets and visualization run
> both paths. The former split (RT-STPS on the receiver, `RTSTPS=off` CSPP-only job, CodeBuild
> fallback) is retired. Never run on real data yet (no sync contact flown).

## Component reference

| Layer | Resource | File |
|---|---|---|
| Ground Station config | `AntennaDownlinkDemodDecodeConfig` (QPSK, Viterbi 1/2, NRZ-M, `UncodedFramesEgress`), tracking config, dataflow endpoint config, mission profile `noaa20_sync` | [`groundstation.tf`](../infra/modules/sync_pipeline/groundstation.tf) |
| Receiver network | Dedicated EC2 + two SGs (AWS dataflow endpoint pattern, spec `d8-sg-role-split`, 2026-12-17): the dataflow endpoint group wears the **endpoint SG** (UDP 55888 to/from the instance SG only) and uses a **dedicated DFEG role** (ENI actions scoped to the receiver subnet and endpoint SG, no S3/KMS, trust with `aws:SourceAccount` + `aws:SourceArn`); the instance wears the **instance SG** (UDP 55888 from/to the endpoint SG, HTTPS egress). The network canary sits on the endpoint SG. *(Superseded 2026-12-17: one self-referencing SG and the shared Ground Station role; the old self rules stay until Step C. Earlier "managed prefix list" wording superseded 2026-11-23.)* | [`ec2.tf`](../infra/modules/sync_pipeline/ec2.tf) |
| Pre-AOS step | `receiver_arm` Lambda: validate contact id, tag `SyncContactId`, start EC2, wait running + SSM Online, run the read-only health script until C1..C7 pass or 120 s elapse, emit `ReceiverReadyFailure` / `DdxReadyFailure` / `ListenerReadyFailure`. No arming command exists. *(Superseded: SSM arm of a listener on :55888.)* | [`lambda.tf`](../infra/modules/sync_pipeline/lambda.tf), [`lambdas/receiver_arm/handler.py`](../lambdas/receiver_arm/handler.py), [`scripts/sync_receiver_health.sh`](../scripts/sync_receiver_health.sh) |
| DDX + live listener | `rtlogic-ddx` (AWS app) decrypts the DTLS stream on `eth1:55888` and sends UDP to `127.0.0.1:50000`; `sync-receiver-listener.service` starts at boot, follows the contact id from the instance tag, writes `spool/<contact>/{combined.cadu,raw_capture.bin}`. *(Superseded: UDP socket on :55888 bound by the arm script.)* | [`scripts/sync_receiver_listen.py`](../scripts/sync_receiver_listen.py), [`scripts/sync_receiver_provision.sh`](../scripts/sync_receiver_provision.sh) |
| Post-LOS handoff | `sync_receiver_finish.sh <bucket> <contact> <date> [outcome]`: rotate the listener segment, build the evidence bundle, upload `evidence/`, `raw/`, then `cadu/` (SSE-KMS). Exit 1 only if `outcome=completed` and the frame capture is empty. No RT-STPS on the receiver | [`scripts/sync_receiver_finish.sh`](../scripts/sync_receiver_finish.sh) |
| Orchestration | Step Functions: wait, `FinishReceiver` (SSM, with `outcome`), poll, stop EC2, then `outcome=failed` -> `NotifyEvidence` (SNS) and end, else `SubmitBatchAggregation`, `StartVisualization` | [`step_functions.tf`](../infra/modules/sync_pipeline/step_functions.tf) || Aggregation (**shared**) | The async pipeline's on-demand Batch aggregation job (`...-agg-queue`, `...-aggregation`, SDR image): `RTSTPS=on CADU_PREFIX=cadu PN_ENCODED=true`, `OUTPUT_BUCKET` = sync bucket, `ASSETS_BUCKET` = SDR bucket | [`infra/modules/batch_compute/`](../infra/modules/batch_compute/), [`scripts/aggregation_entrypoint.sh`](../scripts/aggregation_entrypoint.sh) |
| Triggers | PREPASS → Lambda direct invoke; COMPLETED → state machine. Both filtered on this module's `missionProfileArn` | [`eventbridge.tf`](../infra/modules/sync_pipeline/eventbridge.tf) |
| Alarms | EC2 status checks (with auto-recovery), Lambda errors, Step Functions failures, receiver readiness, `/opt/scripts` drift → shared SNS topic | [`monitoring.tf`](../infra/modules/sync_pipeline/monitoring.tf) |

## What is materially different from the async pipeline

Only what the data forces; everything from the frames in S3 onwards is shared.

- **No S3 buffer before the capture.** The async pipeline can recover from a late Lambda
  because chunks sit in S3 regardless. Here the receiver must be running and its listener
  bound *before* AOS or the pass is lost outright — hence the 600 s
  `contact_pre_pass_duration_seconds` budget (up to 240 s for EC2 running, 120 s for SSM agent
  registration, plus margin) and the dedicated alarms in `monitoring.tf`. Once the capture is
  in S3 it is replayable through the shared job like any async contact.
- **`PN_ENCODED=true`, not `false`.** The async pipeline's SatDump step already
  derandomizes PN before RT-STPS runs. `UncodedFramesEgress` does not — no Reed-Solomon, no
  PN — so the shared job runs RT-STPS with the pristine `config/jpss1.pn-encoded.xml`
  (`PnEncoded="true"`, `frame_sync -> pn -> reed_solomon`) instead of the patched config. Get
  this backwards and RT-STPS silently discards every frame (XORing already-clean data back into
  noise), the same failure mode documented in `ARCHITECTURE.md`'s PN note.
- **One combined capture**, not 22 chunks: there is no fan-out stage on this path.
- **Packet format is not fully verified.** See the open risk below.

## Former blocker -- zero sync windows (resolved 2026-11-19)

From 2026-10-22 to 2026-11-18 Ground Station offered **zero schedulable windows** for the sync
profile while the DigIF profile got many. `docs/SYNC_ONBOARDING_INVESTIGATION.md` attributed this
to onboarding. **That conclusion was wrong**: AWS support confirmed demod/decode onboarding, and
single-factor trials against AWS's `AquaSnppJpss.yml` isolated two config defects (missing
`dataflowEndpointRegion`; `jsonencode`d `unvalidatedJSON`). After the fix the profile gets 21-34
contacts per onboarded station over 7 days. No sync contact has been flown yet, so the packet-format
risk below is now the live one.

## Open risk — packet format unverified

> **Update 2026-11-26.** This was framed as the only open risk; contact #9 showed a broader one (the protocol on the wire is DTLS, fault 5). The packet layout risk remains, now behind DDX: the listener will derive the header length from the VITA-49 flags and keep the raw tee ([spec design 5.4](../.kiro/specs/sync-receiver-ddx/design.md)).

`scripts/sync_receiver_listen.py` assumes the demod/decode `UncodedFramesEgress` stream
uses AWS's "VITA-49 Extension" format with the *same* 4-byte big-endian header layout as
the DigIF "VITA-49 Signal Data/IP Format" reference in `scripts/vita49_extract.py`
(7-word/28-byte header, type in top 4 bits, size in low 16 bits). AWS documents that these
two formats are explicitly different and that the exact layout is provided during
satellite onboarding, not published. **This has not been validated against real traffic.**

If RT-STPS's `frame_sync` fails to lock on the first real capture, the fix is not to
re-guess the header — capture a short sample with `sync_receiver_listen.py --raw-passthrough`
and inspect it by hand against the onboarding-provided spec. The C/T/TSI/TSF flag bits
can change the header length by up to 5 words, which the fixed 7-word assumption does not
account for.

## Packet-format validation gate (REL-5)

> **Updated 2026-12-11 (DDX receiver, applied 2026-12-11 (receiver i-01c2d0e58332a7217), dry run pending).** The gate is still open, but
> two things below changed: the listener now derives the VITA-49 header length from the header's
> flag bits instead of a fixed 7-word/28-byte header (spec `sync-receiver-ddx` task 1.1, with
> per-reason drop counters), and it reads the stream DDX decrypts on `127.0.0.1:50000` instead of
> the raw DTLS socket on `:55888`. The raw tee is kept, so the first real capture still answers the
> layout question. **Statements below about `sync_receiver_arm.sh` describe the pre-DDX receiver (the script is superseded and deleted; the listener is now a boot-time service; see the spec).**

**The sync path is not flight-ready until the packet format has been validated against a
real traffic capture.** The current parser assumes a 7-word/28-byte VITA-49 header — the
same fixed layout used by the DigIF reference scripts. AWS documents the demod/decode
VITA-49 Extension format as explicitly different, with the exact per-satellite layout
provided at onboarding. Until the assumption is confirmed, every pass is a format
validation experiment.

### Clearing the gate

1. **Capture a raw sample.** *(Superseded: the pre-DDX receiver used `sync_receiver_arm.sh`, which is deleted. The DDX listener runs at boot.)*
   The listener writes a raw tee (`--raw-tee ${WORK_DIR}/raw_capture.bin` in the service config, task 1.2).
   This writes every raw UDP payload to `raw_capture.bin` alongside the normal parsed frame stream.
   After the pass, `sync_receiver_finish.sh` uploads it to
   `s3://<bucket>/contacts/<date>/<contact>/raw/raw_capture.bin`.

   Alternatively, run the listener manually with `--raw-passthrough` to capture raw
   payloads only (no VITA-49 header parsing) to the main output file.

2. **Inspect against the onboarding spec.** Open the captured file in a hex editor and
   compare the byte layout to the VITA-49 Extension packet format provided by AWS during
   satellite onboarding. Confirm: header word count, packet-type field position, size
   field position, payload start offset. Check whether the C/T/TSI/TSF flag bits are set
   — these can extend the header by up to 5 words beyond the 7-word assumption.

3. **Confirm RT-STPS frame_sync locks.** Run RT-STPS against a real pass and confirm
   `frame_sync` logs successful lock and produces RDR HDF5 output. Zero RDR output with
   frame-sync errors means the header parsing is stripping too many or too few bytes.
   Zero RDR output with no frame-sync errors means the frames are malformed before
   reaching RT-STPS. Since the shared chain, the aggregation job itself FAILS in the sync
   configuration (`PN_ENCODED=true`) when there is no `RNSCA-RVIRS*.h5` RDR or CSPP yields zero
   SDR/GEO (RDR files are uploaded first as evidence), so the state machine reaches Catch and SNS
   instead of a silent success. A visualization failure notifies via SNS and a metric alarm
   (`SyncPipeline` namespace) before the execution ends.

4. **Record the result.** Once all three steps pass, update this section with the contact
   ID, date, and verified header layout. Until then, treat the `ReceiverReadyFailure`
   metric and the raw tee as diagnostic infrastructure, not a production-ready pipeline.

**Related:** `scripts/sync_receiver_listen.py`'s module docstring has the full header
caveat. The Terraform `ReceiverReadyFailure > 0` alarm (Task 9.1, `monitoring.tf`) fires
during PREPASS if the listener fails to bind before AOS.

---

## Manual prerequisites (installed by hand, outside Terraform)

> **Superseded** by the DDX spec: the receiver is rebuilt from the DDX AMI with user data and scripts pulled from S3 at boot. This section describes the pre-DDX manual install process and is kept as history.

Same pattern as the existing aggregation EC2 (`ARCHITECTURE.md`'s constraints section):
`ec2.tf` deliberately ships no `user_data`. Before the first test, the pre-DDX receiver instance
would have needed files copied to these paths (this is no longer done):

| Path | Contents | Status |
|---|---|---|
| `/opt/scripts/sync_receiver_finish.sh` (executable) | this repo's `scripts/` | Still used by the new receiver |
| `/opt/scripts/sync_receiver_listen.py` | this repo's `scripts/` | Still used by the new receiver; now deployed via user data |
| `/opt/scripts/sync_receiver_arm.sh` (executable) | this repo's `scripts/` | **Deleted (task 12.7): superseded by the listener boot-time service** |

No `/opt/rt-stps` on the receiver since 2026-11-20 (RT-STPS runs in the shared
aggregation job, from the SDR image). The `OptDriftDetected` alarm checks the remaining scripts.

Two receiver constraints found by the 2026-11-20 dry run:

- **Egress path.** The receiver has two ENIs (primary + the dataflow ENI), so AWS gives it no
  automatic public IP, and the default VPC has no NAT or VPC endpoint. Without the Elastic IP
  on the primary ENI (`aws_eip.receiver`, about 3.6 USD/month), SSM Run Command (arm/finish)
  and the S3 upload cannot work. Check `aws ssm describe-instance-information` shows it Online
  a minute after start.
- **Python 3.9.** The AMI ships Python 3.9: `sync_receiver_listen.py` must stay
  3.9-compatible (`from __future__ import annotations`, no `match`). A regression test in
  `tests/test_sync_receiver_listen.py` guards it.

## Enabling it

```hcl
# infra/terraform.tfvars
enable_sdr_pipeline  = true   # required — sync_pipeline reuses its ECR image
enable_sync_pipeline = true
```

`terraform apply` then creates a second, independent mission profile
(`noaa20_sync`) alongside the existing async one. Both can be enabled simultaneously
against the same satellite.

## Choosing which pipeline runs for a given contact

**The mission profile ARN you reserve the contact against decides which pipeline runs.** Both
pipelines' EventBridge rules filter on `detail.missionProfileArn` (`eventbridge.tf` in
`sync_pipeline` and `sdr_pipeline`), so a contact reserved on one profile never triggers the other
state machine. The async rule only matches the Terraform-managed profile (`mission_profile_arn`
output); a contact booked on the legacy unmanaged `2655b0f6-...` profile triggers nothing.
(Until 2026-11-19 the async rule matched any COMPLETED contact, so a sync contact would also have
started the async state machine.)

```bash
# Async (DigIF) — existing pipeline
terraform -chdir=infra output mission_profile_arn

# Sync (demod/decode) — this pipeline
terraform -chdir=infra output sync_pipeline_mission_profile_arn
```

To fly the sync pipeline, pass the **sync** ARN to both `list-contacts` (so the offered
windows reflect this mission profile's tracking config) and `reserve-contact`:

```bash
MP_SYNC=$(terraform -chdir=infra output -raw sync_pipeline_mission_profile_arn)
# satellite_id is the UUID in terraform.tfvars; build the ARN the same way
# existing manual reserve-contact calls do (see docs/CONTACTS.md)
SAT="arn:aws:groundstation:eu-central-1:471112743408:satellite/33f035e1-73f7-47a5-9df8-fbc48636dca8"

aws groundstation list-contacts --status-list AVAILABLE \
  --ground-station "Stockholm 1" --mission-profile-arn "$MP_SYNC" --satellite-arn "$SAT" \
  --start-time <now> --end-time <now+7d> > contacts_sync.json

aws groundstation reserve-contact \
  --mission-profile-arn "$MP_SYNC" --satellite-arn "$SAT" \
  --ground-station "Stockholm 1" \
  --start-time <aos> --end-time <los>
```

Reserving against the async mission profile ARN (the existing `mission_profile_arn`
output) runs the DigIF pipeline exactly as before. The choice is per contact, not a global
switch.

## First sync contact - checklist

A first sync contact is a **packet-format experiment**, not a production pass: expect RT-STPS
frame sync to fail on the first try. The goal is a raw capture you can inspect. Do the steps in
order; each one is cheap except step 6 (paid, ~$105 at Stockholm 1, explicit user go-ahead).

> **Status 2026-11-26: the sync path is BLOCKED by a design fault.** Ground Station dataflow
> endpoint streams are DTLS; the receiver must run the AWS dataflow endpoint application (DDX),
> which it does not. Contacts #8 and #9 both failed. Read
> [`LESSONS_SYNC_FIRST_CONTACTS.md`](LESSONS_SYNC_FIRST_CONTACTS.md) before booking anything.
>
> **Before step 6 (reserve), complete the dry run in [`SYNC_DRY_RUN.md`](SYNC_DRY_RUN.md).**
> The dry run invokes the real Lambda and state machine (not operator credentials) and must
> pass before the contact is booked. See that document for the full deviation list and
> PowerShell commands.

1. **Check the async rule is scoped**: `contact-completed-sdr`'s event pattern must contain
   `missionProfileArn` (done 2026-11-19; `aws events describe-rule --name
   groundstation-noaa20-contact-completed-sdr`). Otherwise a sync contact also starts the async
   state machine.
2. **Prepare the receiver.** The DDX receiver is now deployed from the DDX AMI with user data pulling scripts from S3 at boot.
   Start `groundstation-noaa20-sync-receiver` (`i-01c2d0e58332a7217` since the 2026-12-11 cutover, stopped between contacts).
   On first boot, the system will pull `/opt/scripts/sync_receiver_finish.sh` and `/opt/scripts/sync_receiver_listen.py` from the software bucket.
   Check `python3 --version` and that `/opt/scripts/*.sh` are executable via `ls -la /opt/scripts/`.
   Also check the **shared chain is ready**: the SDR image in ECR contains
   `/opt/rt-stps/config/jpss1.pn-encoded.xml` (rebuilt after 2026-11-20), and the deployed
   `software/aggregation_entrypoint.sh` in the SDR bucket accepts `PN_ENCODED`.
3. **Dry readiness check, no contact.** *(Superseded: the pre-DDX process used `sync_receiver_arm.sh` to start a listener.)*
   The new receiver runs the listener at boot via `sync-receiver-listener.service`.
   Run the same health check the `receiver_arm` Lambda sends (`lambdas/receiver_arm/handler.py`):
   `/opt/scripts/sync_receiver_health.sh` (SSM `AWS-RunShellScript`). Confirm the output is JSON with C1–C7 health checks all `true`.
   Then run `/opt/scripts/sync_receiver_finish.sh <bucket> dryrun-0000 <yyyy/mm/dd>` and check it rotates the listener segment and fails cleanly on an empty capture (returns exit 1).
   Stop the instance.
4. **Check the alarm path.** The sync alarms (`ReceiverReadyFailure`, receiver-arm Lambda errors,
   Step Functions failures) should be `OK` and their SNS topic should have a confirmed subscription.
5. **Choose the window.** `scripts/gs_list_sync_contacts.ps1` (read-only). Prefer Stockholm 1:
   same region as the receiver, and the most offers. Avoid passes in the next 30 minutes: the
   PREPASS arm needs the 600 s pre-pass budget.
6. **Reserve** with the **sync** profile ARN (`reserve-contact` above). Record it in
   `docs/CONTACTS.md` immediately (contact id, window, profile, "sync, format experiment").
7. **During PREPASS** (T-600 s): watch `/aws/lambda/...receiver-arm` logs - EC2 running, SSM
   Online, arm command sent. If `ReceiverReadyFailure` fires, the pass is lost (no S3 buffer).
8. **After LOS**: the sync state machine runs `sync_receiver_finish.sh` (uploads `raw/` then
   `cadu/`), stops the instance, then the shared aggregation job (`PN_ENCODED=true`). Whatever
   the outcome, fetch `s3://<bucket>/contacts/<date>/<contact>/raw/raw_capture.bin`. If RT-STPS
   finds no frames, the capture stays in S3: fix the parser or the PN setting and **replay**
   the aggregation job on it, without a new contact.
9. **Inspect the capture** against the onboarding-provided VITA-49 Extension layout
   ("Clearing the gate" above): header word count, packet type and size fields, payload offset.
10. **Record the result** in this file (verified header layout or what differed) and in
    `docs/CONTACTS.md`. Verify products by evidence, not execution status: `scripts/verify_pass.py`
    does not know the sync state machine yet, so check the S3 prefixes by hand.

## Rollback and AMI refresh of the receiver

Source: [spec design section 10](../.kiro/specs/sync-receiver-ddx/design.md), items 6 and 7.

### Rollback (design 10.6)

1. Revert the change set (git revert of the receiver commits) and re-plan with the `terraform`
   subagent (plan only). The old receiver cannot succeed against DTLS, so there is nothing to
   preserve from it.
2. Show the plan summary to the user and apply only after explicit agreement (saved
   `*.approved.tfplan`, one command, delete the plan file, re-plan to confirm no drift).
3. **Suspend bookings until the dry run passes** ([`SYNC_DRY_RUN.md`](SYNC_DRY_RUN.md)).
4. If only provisioning failed, do not replace the instance again: re-run
   `sync_receiver_provision.sh` over SSM.

What an instance replacement touches (cutover findings F1-F3, 2026-12-11):

- **F2**: replacing the instance replaces only `aws_eip_association` (the EIP itself is a separate
  resource and keeps its address), so the association re-binds to the new instance cleanly.
- **F1**: provisioning ends with a readback against the real DDX REST attribute model
  (`streamConfigs` with `wanConfigs` / `lanConfigs`); a mismatch fails provisioning
  (`provisioning.failed`). The health check C2 reads the same model.
- **F3**: the networkd drop-in that removes the default route on eth1 is named
  `zz-sync-receiver-no-default-route.conf`, so it sorts after `eni.conf` of amazon-ec2-net-utils
  and wins. Provisioning fails loudly if a default route on eth1 remains.

### AMI refresh (design 10.7)

1. Change `receiver_ami_id` and plan (plan only; the AMI must stay owned by the Ground Station
   account and match the name prefix checked at plan time).
2. Apply outside a booked window and **never during a booked contact**, after the usual agreement.
3. Re-run dry run steps 1 to 3 ([`SYNC_DRY_RUN.md`](SYNC_DRY_RUN.md)): provisioned marker and
   user-data log, health JSON C1..C7, one stop/start cycle, instance left `stopped`.
4. The replacement follows the F1-F3 behaviour above; no manual EIP step is needed.