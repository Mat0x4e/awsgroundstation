---
name: aws-ground-station
description: AWS Ground Station knowledge verified on this project's NOAA-20 pipeline, plus the repo's procedures (plan, reserve, process, verify). Use when working on Ground Station contacts, mission profiles, DigIF vs demod/decode (sync) reception, the digital twin, pass planning, CSPP/RT-STPS processing or contact verification in protogroundstation. Also holds the verified receiver and DDX entries: DTLS dataflow endpoint streams and the dataflow endpoint application (DDX) AMI boot traps, dataflow endpoint security group pattern, a demod/decode mission profile that offers 0 contacts (dataflowEndpointRegion, verbatim unvalidatedJSON), receiver NIC and default-route pinning and vCPU allow-list, systemd-networkd drop-in order, Python 3.9 on Amazon Linux 2023.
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
   See `.kiro/skills/terraform-aws/SKILL.md` (two fields are restricted; SNS Subject is not one).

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
- **Uplink is not possible for PBS satellites** - AWS Ground Station team feedback reported by the
  owner 2026-12-16: uplink "can only be enabled after the customer request and pays for spectrum
  licensing", and "only for a satellite the customer owns or has authorization to operate". Do not
  plan or present uplink to a public-broadcast satellite. Details: `docs/SATELLITES_PBS_AND_UPLINK.md`.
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
- **Debug**: CloudWatch/Batch gotchas and the live-canary rule are in `.kiro/skills/terraform-aws/SKILL.md`;
  VIIRS/CSPP/render gotchas in `.kiro/skills/viirs-processing/SKILL.md`; the cross-cutting test and
  verify-by-evidence rules in `.kiro/steering/aws-knowledge.md`.

## Practice vs documentation (what the public docs do not tell you)

- Calibration is all-or-nothing per granule: a partial granule from RF loss is dropped.
- From Stockholm, the Mediterranean is scanned in the opening ~2 min of the contact, at low link
  elevation. On contacts #5 and #6 nothing before ~AOS+2.5 min survived calibration, but that was a
  pipeline bug (numbered chunk directories concatenated with plain `sort`, duplicated granule IDs in the
  RDR), fixed by `sort -V`: after reprocessing all granules calibrate (8 of 8, 8 of 8, 9 of 9). The
  southern basin is still outside the swath.
- Sync opening granule `[practice]`: if the diary (APIDs 0/8/11) starts more than 30 s
  (`Stage1GapLength`) after the first granule start, CSPP 4.1 sends it to the Stage 2 SGP4 fill, which fails
  on the first predicted point (`CMN GEO set up ephemeris and attitude failure`). Measured gaps: 72.2 s and
  73.9 s fail, 5.7 s and 10.0 s pass. Why Stage 2 fails on a leading gap is `[unverified]`. This is a
  different mechanism from the chunk-order bug. See `docs/CONTACTS.md` "Opening-granule loss: two mechanisms".
- Stockholm 1 is the only antenna within reach of the Mediterranean; Bahrain 1 is not available here.
- The effective horizon mask and the 7-day limit above.

## References

- `references/sync-and-digital-twin.md` - sync path status, the "0 contacts" problem and the
  digital-twin test plan (side project).

## Implementation learnings (sync-receiver-ddx)

Full entries (symptom / incorrect / correct) are below in this file, in `.kiro/skills/terraform-aws/SKILL.md` and in `.kiro/steering/aws-knowledge.md`. Where a summary bullet only repeated a full entry it was replaced by this pointer list (2026-12-16 split, nothing lost):

- Contact id on the receiver (instance tag `SyncContactId` via IMDSv2, `instance_metadata_tags`), stale stopped state after `StartInstances`: `terraform-aws` skill, entries "EC2 -- Instance Tags Are Not Readable From IMDS..." and "EC2 -- DescribeInstances Right After StartInstances...".
- NIC and route pinning, receiver type allow-list (>= 4 vCPUs): entry "DDX Receiver -- Pin the Stream NIC AND the Default Route..." below.
- Test guards, test interpreter on 3.12, `journalctl -b` and stubs that reject invalid arguments: steering `aws-knowledge.md`. The awslogs execution-role permission: `terraform-aws` skill.

Project-only facts that are not in any entry:

- **Dry run DR-1 (2026-12-11)** [practice]: cold start from `stopped` to C1-C7 pass is ~88.6 s (one 32 s outlier), well inside the 600 s pre-pass. DDX answers a replayed real ClientHello with a HelloVerifyRequest (48 B, handshake type 3) in ~5 ms; that is the only DTLS proof possible without a Ground Station peer.
- **DDX REST statistics** [practice]: `http://localhost:80/rest/dataDefender/_attribute/streamStatuses/` (per-stream `wanPackets*`, `wanProtocol` = "Awaiting Configuration" before a peer, `dataPacketsReceived`) and `.../overviewStatus/`; counters are per DDX start; unknown attribute -> HTTP 400. Collected by finish into the evidence (`ddx-*.json`).
- **DDX monitor quirks** [practice]: `systemMonitor` reports `chronySynchronized = false` although `chronyc tracking` shows Amazon Time Sync at us-level offset; trust chronyc. The AMI's `aws-groundstation-startup.service` fails at boot (no `WorkingDirectory`); DDX runs from the baked software regardless.
- [PLACEHOLDER: first-DDX-contact learnings.]

# Verified entries (symptom / incorrect / correct)

Moved verbatim from the former `.kiro/steering/aws-knowledge.md` (split decided 2026-12-16). They are
the full text behind the short facts above. EC2, IMDS, EIP, Batch and CloudWatch entries are in
`.kiro/skills/terraform-aws/SKILL.md`; test-environment and stub rules are in
`.kiro/steering/aws-knowledge.md`.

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

## DDX Receiver -- Pin the Stream NIC AND the Default Route Explicitly; Allow Only 4+ vCPU Types

Builds on "DDX AMI -- Three Boot Traps" above (implementation in `scripts/receiver_user_data.sh.tftpl` and `sync_receiver_provision.sh`).

**Symptom**: DDX is `active` but the DTLS session never establishes, or the instance is up but SSM stays Offline after a rebuild. A 2-vCPU type is silently accepted by Terraform and DDX dies with `status=215/CPUAFFINITY`.

**Root cause**: the pins are side effects of boot order unless the user data states them: the stream follows the first default route, and the default route follows DHCP order across two ENIs. The vCPU floor is only enforced by systemd on the instance.

❌ INCORRECT: trust the AMI's saved stream and DHCP route order; leave `receiver_instance_type` a free string.

✅ CORRECT: (1) stream `wanConfigDevice` = `eth1` written by user data and saved; (2) log the default routes and WARN if one is on the dataflow device (`eth0` only); (3) `receiver_instance_type` has a Terraform `validation` allow-list of five types, all >= 4 vCPUs: `c6i.xlarge`, `c6i.2xlarge`, `c6i.4xlarge`, `c5.xlarge`, `m6i.xlarge` (`infra/modules/sync_pipeline/variables.tf`); (4) `receiver_arm` verifies readiness (health script) before AOS.

**Rule**: encode a vendor floor (vCPU count) as a plan-time validation, not as a runtime surprise. The same applies to a NIC or route assumption: state it and check it.

[PLACEHOLDER task 15.4: what the first dry run and first DDX contact teach (timing, DTLS handshake evidence, health-script gaps). Fill in; do not guess.]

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

**✅ CORRECT** (AWS pattern, applied by spec `d8-sg-role-split` Step B, 2026-12-17): two SGs.
The DFEG wears an **endpoint SG** (`aws_security_group.dataflow_endpoint`) with UDP egress on the
stream port to the instance SG only; the receiver instance wears the **instance SG** with UDP ingress
on that port from the endpoint SG (plus the reverse pair, kept for tracked return traffic). The DFEG
uses a **dedicated role** (`aws_iam_role.dfeg`): ENI create/delete and ENI permission actions scoped to
the receiver subnet and the endpoint SG, three region-scoped Describe calls, no S3 or KMS. Trust:
`groundstation.amazonaws.com` with `aws:SourceAccount` and `aws:SourceArn` like
`arn:aws:groundstation:<region>:<account>:dataflow-endpoint-group/*` (the group id changes on every
replacement). Doc: https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.vpc-configuration.html
*(Superseded 2026-12-17: one shared SG with `self = true` UDP rules and the shared Ground Station
role. It worked on a real contact but mixed two jobs per SG and per role.)*

**Related facts** [practice]:
- The X-ENI exists only during a contact: CloudTrail shows `CreateNetworkInterface` +
  `CreateNetworkInterfacePermission` by `AWSGroundStationSession` about 14-15 minutes before AOS,
  with `subnetId` and `groupSet` = the DFEG's SG list and no tags, and `DeleteNetworkInterface` after
  the post-pass. So the role and trust conditions cannot be exercised before a contact; watch
  CloudTrail at PREPASS on the first contact after a change.
- Changing `security_details` (role or SGs) **replaces** the DFEG (`awscc` plan: `forces replacement`
  on `endpoint_details`; observed: destroy 1m04s, create 51s, new id). The mission profile references
  the endpoint by **name and region** only, so it is not replaced. Only replace with no contact in
  SCHEDULED/SCHEDULING/PREPASS/PASS/POSTPASS.
- Unset `contact_pre_pass_duration_seconds` / `contact_post_pass_duration_seconds` came back as
  120/120 on the new group (AWS documents only the 30-480 s range).

**Rule**: read the doc for the exact delivery mechanism before writing SG rules. Validate with a
canary in the same subnet and SG (`lambdas/network_canary`, `docs/SYNC_DRY_RUN.md` Step 1b).

---

## systemd-networkd -- Drop-ins Merge by File Name; amazon-ec2-net-utils `eni.conf` Beats a `10-` Drop-in
**Symptom**: eth1 (stream NIC) carried a main-table default route (`default via 172.31.16.1 dev eth1 metric 513`) although a drop-in set `UseGateway=false`; health check C6 failed at cutover (2026-12-11).
**Root cause**: networkd merges drop-ins with the same file name across `/etc` and `/run`, then applies them in lexical order; for the same key the later name wins. amazon-ec2-net-utils writes `eni.conf`, which re-enables `UseGateway`. `10-sync-receiver-no-default-route.conf` sorts before `eni.conf`, so the drop-in lost.
❌ INCORRECT: `10-sync-receiver-no-default-route.conf` with `[DHCPv4] UseGateway=false` (overridden), or `UseGateway` under `[DHCPv6]` (the key does not exist there).
✅ CORRECT: name the drop-in `zz-sync-receiver-no-default-route.conf` so it sorts last, use `[IPv6AcceptRA]` for the IPv6 side, and fail loudly at boot if `ip route show default dev eth1` is not empty.
**Rule**: a drop-in that must override a vendor or agent-generated one needs a name that sorts after it; verify the effective result (`networkctl status`, `ip route`), not the file content.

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
