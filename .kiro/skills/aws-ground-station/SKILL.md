---
name: aws-ground-station
description: AWS Ground Station knowledge verified on this project's NOAA-20 pipeline, plus the repo's procedures (plan, reserve, process, verify). Use when working on Ground Station contacts, mission profiles, DigIF vs demod/decode (sync) reception, the digital twin, pass planning, CSPP/RT-STPS processing or contact verification in protogroundstation.
---

# AWS Ground Station - protogroundstation

Two kinds of content, kept separate on purpose:

- **Public/AWS facts**: from AWS documentation, cited by URL.
- **Verified in this project**: marked `[practice]`, observed on real contacts. Where practice
  differs from public documentation, practice wins and the difference is stated.

Anything not verified is marked `[unverified]`. Do not turn an `[unverified]` item into a fact.

## Project constants

| | |
|---|---|
| Account / region | `471112743408` / `eu-central-1` (SSO profile `AWSAdminAccess-471112743408`) |
| Satellite | NOAA-20 (JPSS-1), NORAD 43013 - HRD X-band 7812 MHz, RHCP, QPSK, 15 Msps, 30 MHz wide |
| Mission profiles | async DigIF -> S3: `terraform -chdir=infra output mission_profile_arn`; sync demod/decode: `... output sync_pipeline_mission_profile_arn` |
| Antennas onboarded for NOAA-20 | Cape Town 1, Hawaii 1, Ohio 1, Oregon 1, Stockholm 1 [practice] |
| Scheduler cron | **DISABLED on purpose** (it once booked two unintended paid contacts). Reserve by hand. |

## Hard rules

1. **A reservation is a paid act.** ~$110-130 for a ~10.5 min narrowband contact. Never script
   `reserve-contact` without the user's explicit go-ahead.
2. **`terraform apply` is run by the orchestrating session only, with the user's explicit agreement**
   (rule in `.kiro/steering/delegation-and-safety.md`). No CI pipeline; apply runs locally from
   `infra/`. Show the plan summary, wait for the go-ahead, save it as `*.approved.tfplan`, apply that
   file, then delete it. Subagents stay plan-only; the `block-terraform-apply` hook guards against
   accidents (it cannot prove agreement: approval is a filename).
   Re-enabling the scheduler cron through an apply once booked two unintended paid contacts.
3. **7-day wall** [practice]: `ListContacts` throws `ResourceLimitExceededException` beyond 7 days
   ahead on this account.
4. **Plan against `ListContacts`, never against a propagator alone** [practice]: AWS offers only a
   subset of the geometrically possible passes (shared antennas).
5. **Effective horizon mask is ~10 deg, not 5** [practice] (window-edge elevation 9-11 deg over 32 offers).
6. **IAM/EC2 `description` fields must be ASCII**; `terraform validate` will not catch it.
   See `.kiro/steering/aws-knowledge.md`.

## Pricing and signal facts

- NOAA-20 HRD is 30 MHz wide, below the 40 MHz threshold, so it bills as **narrowband ($10/min)**,
  not wideband (AWS pricing page). The v15 deck assumed wideband: wrong.
- On-demand rates are **per site**; the pricing web page shows no figures, the Price List API does:
  `aws pricing get-products --service-code AWSGroundStation --region us-east-1`. Effective
  2026-09-01: $10 narrowband / $22 wideband at Bahrain, Cape Town, Ireland, Ohio, Oregon,
  Singapore, Stockholm; **$15 / $25 at Alaska, Dubbo, Hawaii, Punta Arenas**. Cost Explorer for
  this account confirms (Hawaii 1 billed $15/min) [practice]. Reserved rates are not in the API.
- Billing is per minute, rounded up (contact #10: 11m01s billed 12 min = $120, usage type
  `EUN1-Stockholm1-Contact-Narrowband-Minute`). Contacts ending **FAILED** (customer-side
  configuration fault: #8, #9) were **not billed**: Cost Explorer shows no Ground Station charge for
  November 2026 [practice]. AWS's billing page does not state this; do not rely on it as a rule.
- DigIF ships ~30x the demodulated bitstream: one ~10 min contact is ~43-59 GB of `.pcap`
  (22-27 chunks of ~2.18 GB) [practice].
- Public-broadcast (PBS) satellites such as NOAA-20: AWS manages the ephemeris; custom ephemeris
  goes through `CreateEphemeris` (enabled via support).
- AWS example template for JPSS DigIF is `AquaSnppJpssTerraDigIF.yml`; the demod/decode example is
  `AquaSnppJpss.yml` ([AWS example](https://docs.aws.amazon.com/ground-station/latest/ug/aqua-snpp-jpss.html)).

## Two reception paths

| | Async (DigIF) | Sync (demod/decode) |
|---|---|---|
| Config | `AntennaDownlinkConfig` -> `S3RecordingConfig` | `AntennaDownlinkDemodDecodeConfig` (`UncodedFramesEgress`) -> `DataflowEndpointConfig` |
| Delivery | `.pcap` chunks in S3 after the contact | live UDP to a receiver EC2 during the contact |
| Safety net | S3 holds the data; replayable | none: receiver must be listening before AOS |
| Receiver software | none (S3 delivery) | **AWS dataflow endpoint application (DDX)** from the shared private AMI `groundstation-al2023-ddx2.6.2-ami-*`: Ground Station opens a **DTLS 1.2** session to the endpoint and streams only once DDX answers; DDX forwards plain UDP to `127.0.0.1:50000`. A raw UDP socket on the endpoint port gets only ClientHello retransmits (contact #9) |
| RT-STPS PN | `PnEncoded="false"` (SatDump derandomizes upstream) | `PnEncoded="true"` (no PN, no Reed-Solomon in the egress) |
| Status | flown on several contacts (`docs/CONTACTS.md`) | **contacts offered since 2026-11-19** (fix: `dataflowEndpointRegion` + verbatim `unvalidatedJSON`). Flown 3 times: #8 FAILED (config faults, fixed), #9 FAILED (no DDX), **#10 (2026-12-13, DDX receiver) delivered frames, RDR and SDR** [practice]. Receiver rebuild specified in `.kiro/specs/sync-receiver-ddx`; read `docs/LESSONS_SYNC_FIRST_CONTACTS.md` and `docs/DDX_AMI_INSPECTION.md` first |

Details: `docs/ARCHITECTURE.md` (async), `docs/SYNC_PIPELINE.md` (sync).

## Procedures

- **Plan a pass**: `scripts/plan_pass.py --days 7 --contacts-json contacts.json --step 5`
  (SGP4 + VIIRS swath + sun geometry). Runbook: `docs/MEDITERRANEAN_PASS.md` section 6.
- **List / reserve** (always pass the mission profile ARN of the path you want; EventBridge rules
  filter on it): see `docs/SYNC_PIPELINE.md` "Choosing which pipeline runs".
- **Verify a pass**: `python scripts/verify_pass.py <contact-id> --date YYYY/MM/DD --save-report output/contact-NN_...`
- **Pull products**: `aws s3 sync ... --exact-timestamps` (sidecars keep the same size when re-rendered).
- **Contact log**: `docs/CONTACTS.md`. Record every contact there, including failures.
- **Debug**: CloudWatch/Batch gotchas and the live-canary rule are in `.kiro/steering/aws-knowledge.md`.

## Practice vs documentation (what the public docs do not tell you)

- Calibration is all-or-nothing per granule: a partial granule from RF loss is dropped.
- From Stockholm, the Mediterranean is scanned in the opening ~2 min of the contact, at low link
  elevation; on contacts #5 and #6 nothing before ~AOS+2.5 min survived calibration. Cause of the
  early-granule loss is **not proven** `[unverified]`.
- Stockholm 1 is the only antenna within reach of the Mediterranean; Bahrain 1 is not available here.
- The effective horizon mask and the 7-day limit above.

## References

- `references/sync-and-digital-twin.md` - sync path status, the "0 contacts" problem and the
  digital-twin test plan (side project).

## Implementation learnings (sync-receiver-ddx)

Full entries (symptom / incorrect / correct) are in `.kiro/steering/aws-knowledge.md`. In short:

- **Contact id on the receiver**: instance tag `SyncContactId` written by `receiver_arm` (`ec2:CreateTags`, works while stopped), read by the listener over IMDSv2 at `/latest/meta-data/tags/instance/SyncContactId`. Needs `instance_metadata_tags = "enabled"`; without it the path is 404.
- **NIC and route**: DDX stream pinned to `eth1`, default route on `eth0` only; both written and logged by the user data. Receiver type allow-list: `c6i.xlarge`, `c6i.2xlarge`, `c6i.4xlarge`, `c5.xlarge`, `m6i.xlarge` (>= 4 vCPUs for `CPUAffinity=2..15`).
- **Stale stopped state**: a `DescribeInstances` right after `StartInstances` can show the old `stopped` and `StateReason`; judge by transition, not by the first poll.
- **Guards**: anchor test paths on `__file__` and assert a non-empty scan; `/*` in a string is not a comment; heredoc bodies are values.
- **Test interpreter**: keep `test_env` on 3.12 (production Lambda runtime); cp312 wheels do not import on 3.14.
- **Dry run DR-1 (2026-12-11)** [practice]: cold start from `stopped` to C1-C7 pass is ~88.6 s (one 32 s outlier), well inside the 600 s pre-pass. DDX answers a replayed real ClientHello with a HelloVerifyRequest (48 B, handshake type 3) in ~5 ms; that is the only DTLS proof possible without a Ground Station peer.
- **DDX REST statistics** [practice]: `http://localhost:80/rest/dataDefender/_attribute/streamStatuses/` (per-stream `wanPackets*`, `wanProtocol` = "Awaiting Configuration" before a peer, `dataPacketsReceived`) and `.../overviewStatus/`; counters are per DDX start; unknown attribute -> HTTP 400. Collected by finish into the evidence (`ddx-*.json`).
- **DDX monitor quirks** [practice]: `systemMonitor` reports `chronySynchronized = false` although `chronyc tracking` shows Amazon Time Sync at us-level offset; trust chronyc. The AMI's `aws-groundstation-startup.service` fails at boot (no `WorkingDirectory`); DDX runs from the baked software regardless.
- **Evidence gaps found only live**: `journalctl --since boot` is invalid (use `-b`); the shared Batch execution role must hold log writes on every job's awslogs group (aggregation logs had never reached CloudWatch). Both in `aws-knowledge.md`.
- [PLACEHOLDER: first-DDX-contact learnings.]