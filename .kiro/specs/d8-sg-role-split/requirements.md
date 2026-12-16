# Requirements: Split the Sync Path Security Group and the Reused DFEG IAM Role (decision D8)

## Introduction

Decision D8 of [`sync-receiver-ddx`](../sync-receiver-ddx/design.md) (section 11.1, deviation row 1
and 2 of its section 11.3) accepted two pieces of technical debt as **temporary**, to be resolved
"by a separate change after the first successful DDX contact":

1. **One security group (SG)** `sg-0700b5a896be51fd0` (`groundstation-noaa20-sync-receiver`) is worn
   by the receiver instance's two ENIs, by the ENI Ground Station creates in our subnet during a
   contact, and by the network canary Lambda. Its rules are "self" rules (UDP 55888 in and out to
   itself) plus HTTPS egress.
2. **One IAM role** `groundstation-noaa20-demo-groundstation-role` is used both for the async S3
   recording config (S3 + KMS rights) and as the dataflow endpoint group (DFEG) role (EC2 ENI
   rights). Its trust policy has no `aws:SourceAccount` / `aws:SourceArn` condition.

The trigger is met: contact #10 (2026-12-13, Stockholm 1, `COMPLETED`, frames, RDR and SDR
produced; [`docs/CONTACTS.md`](../../../docs/CONTACTS.md) "Contact #10") was the first successful
DDX contact. This spec defines the target topology (an endpoint SG, an instance SG, a dedicated
DFEG role), how it is reached without risking a booked contact, and how it is validated before the
next paid contact under the repo's dry-run rules.

Companion document: [`design.md`](design.md). Plan: [`tasks.md`](tasks.md). Facts that were read
from the live account on 2026-12-16 (read-only) are in design section 2.

### Decisions already taken (not open)

| Id | Decision | Source |
|----|----------|--------|
| D8 | Target state: two security groups per the AWS "VPC configuration with a dataflow endpoint" page plus a dedicated DFEG role. Separate change, after the first successful DDX contact, with its own dry run | `sync-receiver-ddx` D8, user 2026-11-26 |
| D7 | Terraform: subagents plan only; the orchestrator applies after the owner's explicit agreement on a plan summary; one apply at a time; a change is never applied while a sync contact is booked | repo rule (`delegation-and-safety.md`) |
| D5 | Full-pass bookings only; nothing is reserved without the owner's explicit go-ahead | `sync-receiver-ddx` D5, `aws-ground-station` skill hard rule 1 |

## Glossary

- **Endpoint SG**: the SG referenced by the DFEG (`securityGroupIds`); worn by the ENI Ground
  Station creates in our subnet ("AWS GroundStation X-ENI", transient). AWS docs call it "Security
  Group 2".
- **Instance SG**: the SG worn by the receiver instance's ENIs (primary `eth0`, dataflow ENI
  `eth1`, `172.31.23.74`). AWS docs call it "Security Group 1". Keeps the existing Terraform
  resource `aws_security_group.receiver`.
- **DFEG role**: the IAM role in the DFEG `securityDetails.roleArn`; Ground Station assumes it to
  create and delete the X-ENI.
- **X-ENI**: the ENI Ground Station creates in the DFEG subnet around a contact. Observed on #10:
  created 10:56:06 UTC, deleted 11:27:39 UTC, for a contact whose AOS was 11:10:44 UTC.
- **Step A / B / C**: the three apply steps of the design (additive; DFEG swap; cleanup).
- **DR-2**: the dry run of this change, reusing the DR-1 procedure
  ([`docs/SYNC_DRY_RUN.md`](../../../docs/SYNC_DRY_RUN.md) "2026-12-11 -- DR-1").

---

## R1 - Two security groups

**User story:** As the project owner, I want the Ground Station endpoint ENI and the receiver
instance to wear different security groups, so that only the endpoint SG can send the DTLS stream
to the receiver and no resource wearing the instance SG can impersonate Ground Station.

#### Acceptance Criteria
1. WHEN the change is applied THEN a new SG `<project>-sync-dataflow-endpoint` (endpoint SG) SHALL
   exist in the default VPC, with an ASCII-only description, and `aws_security_group.receiver`
   SHALL remain the instance SG (not replaced; its immutable description stays).
2. WHEN the DFEG is planned THEN `security_group_ids` SHALL be `[endpoint SG]` only.
3. WHEN the instance SG is reviewed THEN it SHALL be attached to the instance (primary ENI) and the
   dataflow ENI exactly as today, and SHALL NOT be referenced by the DFEG or the canary.
4. WHEN the instance SG ingress is reviewed AFTER STEP C (Steps A and B are additive: the old self-referencing rules stay until Step C, design 5.2 and 7) THEN it SHALL contain one UDP rule on
   `receiver_wan_port` whose source is the endpoint SG, and SHALL NOT contain a self-referencing
   rule or any CIDR rule.
5. WHEN the instance SG egress is reviewed AFTER STEP C (A and B keep the old self egress) THEN it SHALL contain HTTPS (TCP 443) to `0.0.0.0/0`
   (unchanged: SSM, S3, CloudWatch, KMS over the EIP) and one UDP rule on `receiver_wan_port` to the
   endpoint SG, and nothing else.
6. WHEN the endpoint SG is reviewed THEN its egress SHALL be one UDP rule on `receiver_wan_port` to
   the instance SG (replacing the provider-removed default allow-all egress), and its ingress SHALL
   be one UDP rule on `receiver_wan_port` from the instance SG (reverse path, see design D-2); no
   CIDR rule SHALL exist on either SG for the WAN port.
7. WHEN the SG rules are expressed THEN rules that reference the other SG SHALL cause no Terraform
   dependency cycle (`terraform validate` clean).

## R2 - Network canary wears the endpoint SG

**User story:** As the operator, I want the canary to wear the SG the real X-ENI will wear, so that
the `dtls_replay` check exercises the new rule pair from the true source side.

#### Acceptance Criteria
1. WHEN the canary Lambda is planned THEN its `vpc_config.security_group_ids` SHALL be the endpoint
   SG only, in the receiver subnet (unchanged).
2. WHEN the canary is invoked in `dtls_replay` mode after Step A THEN the result SHALL be `pass`
   with source `172.31.23.74:55888` (HelloVerifyRequest or ServerHello), and the closed-port control
   SHALL return `no_reply`.
3. WHEN canary comments and docstrings name the SG THEN they SHALL say "endpoint SG", not "receiver
   SG".

## R3 - Dedicated DFEG role

**User story:** As the project owner, I want a role that can only do what Ground Station needs to
place the X-ENI, with a trust policy that blocks the confused-deputy case, so that the async S3
delivery role no longer carries ENI rights and the DFEG role carries no S3 or KMS rights.

#### Acceptance Criteria
1. WHEN the change is applied THEN a new role `<project>-<environment>-groundstation-dfeg-role`
   SHALL exist, defined in `infra/modules/sync_pipeline/iam.tf`, and the DFEG `role_arn` SHALL be
   that role. The sync module SHALL no longer take `groundstation_role_arn`.
2. WHEN the trust policy is reviewed THEN it SHALL allow `sts:AssumeRole` for
   `groundstation.amazonaws.com` only, with `StringEquals aws:SourceAccount = <account>` and
   `ArnLike aws:SourceArn = arn:aws:groundstation:<region>:<account>:dataflow-endpoint-group/*`
   (the exact condition form shown in the AWS "Use AWS Ground Station Dataflow endpoint groups"
   page; the wildcard id is the only workable form with Terraform, see design D-4).
3. WHEN the permissions policy is reviewed THEN it SHALL contain only: `ec2:CreateNetworkInterface`
   on network-interface/* (account, region), the exact subnet ARN and the exact endpoint SG ARN;
   `ec2:CreateNetworkInterfacePermission` and `ec2:DeleteNetworkInterfacePermission` on
   network-interface/* (account, region); `ec2:DeleteNetworkInterface` on network-interface/*
   (account, region); and `ec2:DescribeSubnets`, `ec2:DescribeVpcs`, `ec2:DescribeSecurityGroups`
   on `*` conditioned on `ec2:Region`. It SHALL NOT contain `s3:*`, `kms:*` or a wildcard action.
4. WHEN the policy is simulated (`iam simulate-principal-policy`) THEN the seven actions SHALL be
   `allowed` against the in-scope ARNs and `implicitDeny` for `s3:PutObject` on the reception bucket
   and for `kms:Decrypt` on the pipeline key.
5. WHEN the role is reviewed THEN its `description` SHALL be ASCII only.

## R4 - Replacement scope and contact freeze

**User story:** As the operator, I want a change that replaces the DFEG to be applied only when no
contact can be affected, so that the paid contact cannot be lost to an infrastructure change.

#### Acceptance Criteria
1. WHEN Step B (DFEG replacement) is planned or applied THEN `aws groundstation list-contacts` for
   the sync mission profile SHALL show no contact in `SCHEDULED`, `SCHEDULING`, `PREPASS`, `PASS` or
   `POSTPASS`, checked at plan time and again immediately before the apply; `AVAILABLE` offers are
   not reservations and do not block.
2. WHEN a sync contact exists in any of those states THEN Step B SHALL NOT be applied; the step is
   rescheduled after that contact's X-ENI is gone (design 6.1: observed lifetime about 31 minutes
   around a contact; the freeze keeps a margin of at least 60 minutes after the post-pass end).
3. WHEN Step B is applied THEN no contact SHALL be reserved on the sync mission profile until the
   post-apply verification of R6.4 has passed.
4. WHEN Step C touches the shared role policy THEN no contact of ANY mission profile SHALL be in the
   states of R4.1 (the async path reads that role for S3 delivery).
5. WHEN Step A, Step B or any DR-2 run is executed THEN the contact freeze of R4.1 SHALL be checked first (DR-2 starts the receiver and uses the shared network path); the states to treat as not idle are SCHEDULED, SCHEDULING, PREPASS, PASS, POSTPASS and CANCELLING.
5. WHEN any step runs THEN the apply SHALL be one command on a saved `*.approved.tfplan` file, only
   after the owner's explicit agreement to the plan summary (D7).

## R5 - Staged apply with a predictable plan shape

**User story:** As the owner, I want the change split so that only one step is visible to Ground
Station and every step has a known, reviewable plan.

#### Acceptance Criteria
1. WHEN Step A is planned THEN it SHALL show only: 1 SG add, 2 endpoint-SG rule adds, 1 role add,
   1 role policy add, in-place updates of `aws_security_group.receiver` (rules added, old self rules
   kept) and of the canary Lambda (`vpc_config`), and output changes; NO change to the DFEG, the
   instance, the ENIs, the mission profile or any config.
2. WHEN Step B is planned THEN it SHALL show exactly one `-/+` (DFEG
   `awscc_groundstation_dataflow_endpoint_group.receiver`, forced by `security_details`) and no
   other resource change besides the output `dataflow_endpoint_group_arn` (known after apply); NO
   change to the mission profile, any `awscc_groundstation_config`, the instance, the ENIs or the
   EIP.
3. WHEN Step C is planned THEN it SHALL show only: in-place `aws_security_group.receiver` (old self
   ingress and egress removed) and in-place `module.security.aws_iam_role_policy.groundstation`
   (the two `DataflowEndpoint*` statements removed); no add, no destroy.
4. WHEN a plan differs from its expected shape THEN the difference is a finding and the step SHALL
   NOT be applied until it is explained.
5. WHEN each apply has run THEN a re-plan SHALL show "No changes".

## R6 - Validation before the next paid contact (DR-2)

**User story:** As the operator, I want the dry run rules of the repo applied, so that nothing is
discovered at AOS.

#### Acceptance Criteria
1. WHEN DR-2 is prepared THEN its deviation table (design 8.2) SHALL be copied to a `docs/CONTACTS.md`
   entry BEFORE the run, with the validation and the residual of each row.
2. WHEN DR-2 runs THEN it SHALL use the real principals (real `receiver_arm` Lambda, real canary
   Lambda, real state machine; no operator credentials substituted except to invoke them and read
   evidence) and start the receiver from `stopped`.
3. WHEN Step A has been applied THEN the canary `dtls_replay` SHALL pass from the endpoint SG, one
   cold start through the real `receiver_arm` SHALL reach health C1-C7 (proves HTTPS egress and the
   SG attachments), and one FAILED-path state machine run (`outcome = failed`) SHALL upload evidence
   to S3 (proves S3/KMS egress from the instance SG).
4. WHEN Step B has been applied THEN the DFEG SHALL be `HEALTHY` with the new role and endpoint SG,
   the same endpoint name, address `172.31.23.74`, port 55888, MTU 1500, and pre-pass/post-pass
   durations equal to those of the replaced group (120/120); `list-contacts` for the sync mission
   profile SHALL still return `AVAILABLE` offers; the canary SHALL pass again.
5. WHEN DR-2 ends THEN the residuals (design 8.2 rows 1 and 2: trust-condition evaluation and X-ENI
   creation can only happen at a live contact) SHALL be stated to the owner BEFORE a contact is
   booked, and acknowledged.

## R7 - Rollback

#### Acceptance Criteria
1. WHEN a step fails or its verification fails THEN the documented rollback SHALL be: revert that
   step's change set, re-plan, apply after the owner's agreement; for Step B the rollback plan SHALL
   re-create the DFEG with the previous role and SG (both still exist until Step C).
2. WHEN Step C has not been applied THEN the old self rules and the old role statements SHALL still
   exist, so a Step B rollback is possible without recreating them.
3. WHEN the first contact after Step B fails to create the X-ENI (CloudTrail shows no
   `CreateNetworkInterface` by `AWSGroundStationSession`, or an `AccessDenied` on it) THEN Step C
   SHALL NOT be applied, and the DFEG SHALL be rolled back (R7.1) before the next booking.

## R8 - Gate before cleanup (Step C)

#### Acceptance Criteria
1. WHEN Step C is proposed THEN the first contact after Step B SHALL have `COMPLETED` with evidence
   (design 8.4): X-ENI created and deleted by `AWSGroundStationSession` under the new role,
   `ddx-streamStatuses.json` with `wanPacketsReceived > 0`, frames in S3.
2. WHEN the owner prefers to run Step C earlier THEN that is an open question (OQ-1) the owner
   decides; the default in `tasks.md` is gated.

## R9 - Tests and guards

#### Acceptance Criteria
1. WHEN the Terraform changes THEN a pytest guard SHALL read the module's `.tf` sources and assert:
   the DFEG references the endpoint SG and the dedicated role (not `var.groundstation_role_arn`);
   the instance SG has no `self = true` rule (after Step C) and the canary uses the endpoint SG; the
   DFEG role policy has no `s3:` or `kms:` action and no `*` action; the trust policy contains both
   condition keys. The guard SHALL fail when each of these is reverted (mutation check recorded).
2. WHEN `tests/test_terraform_ascii.py` runs THEN it SHALL stay green (new descriptions and names
   ASCII).
3. WHEN canary code or docstrings change THEN `tests/test_network_canary.py` SHALL stay green.
4. WHEN the whole suite runs THEN it SHALL be 100% green before each step's plan summary is shown.

## R10 - Security and tooling

#### Acceptance Criteria
1. WHEN `*.tf` files change THEN `terraform validate`, `terraform fmt -check` and Checkov on the
   changed files SHALL be clean; every skip SHALL carry a justification comment (ASCII).
2. WHEN IAM changes THEN no new permission SHALL be broader than today for any principal; the DFEG
   role SHALL be strictly narrower than the role it replaces on the DFEG path.
3. WHEN Terraform runs THEN providers SHALL come from the shared plugin cache, with one
   `terraform init` at a time, and the 32-bit build limit noted (delegation-and-safety.md).

## R11 - Documentation and learning

#### Acceptance Criteria
1. WHEN the change is applied THEN the deviation register of `sync-receiver-ddx` (section 11.3 rows
   1 and 2) SHALL be marked resolved by this spec (a pointer, not an edit of the locked spec), and
   `docs/LESSONS_SYNC_FIRST_CONTACTS.md` follow-up "Split the shared receiver/DFEG security group
   and the reused DFEG role" SHALL be updated to its real status.
2. WHEN docs describe the receiver SG THEN `docs/SYNC_PIPELINE.md`, `docs/ARCHITECTURE.md` and the
   `aws-ground-station` skill entry "Ground Station Dataflow Endpoint -- Security Group Is NOT the
   Agent Pattern" SHALL describe the two-SG pattern; superseded statements are marked, not deleted.
3. WHEN learnings are found (X-ENI lifetime, action set seen in CloudTrail, replacement semantics,
   canary SG) THEN they SHALL be backported in symptom / incorrect / correct form to the
   `aws-ground-station` skill (and `terraform-aws` skill for Terraform specifics).
4. WHEN this spec is finished THEN a PR hand-off with a ready-to-paste title and description SHALL
   be prepared (the owner opens and merges PRs).

---

## Assumptions

- No sync contact is booked now: `list-contacts` (SCHEDULED, SCHEDULING, PASS, PREPASS, POSTPASS)
  returned an empty list on 2026-12-16 ~11:48 UTC for the next 6 days. Re-checked at every step.
- The `awscc` provider forces replacement for `security_details` changes (AWS CloudFormation
  reference: `RoleArn`, `SecurityGroupIds`, `SubnetIds`, `EndpointDetails` are "Update requires:
  Replacement"). To be confirmed by the real plan; not read from the provider schema in this session.
- Ground Station evaluates the DFEG role trust conditions only at contact time (X-ENI creation by
  `AWSGroundStationSession`; CloudTrail shows no assumption at DFEG creation). Verified for
  creation by CloudTrail; the SourceArn form at contact time is [doc] only.
- A replaced DFEG keeps its endpoint name, so the dataflow-endpoint config and the mission profile
  (which reference the NAME and region only, verified live) need no change.

## Out of scope

- Python 3.14 upgrade (separate spec).
- Hardening the async S3-recording role trust policy (AWS shows `aws:SourceAccount` and
  `aws:SourceArn = config/s3-recording/<id>` conditions for it). Candidate follow-up, see design
  section 11 (OQ-4).
- Moving the receiver to a dedicated VPC or changing subnet/AZ (deviation 7/8 of the DDX spec).
- A third SG that separates the primary ENI from the dataflow ENI (considered and rejected, design
  D-1).
- Network ACLs, VPC Reachability Analyzer as a gate (optional evidence only).
- Changing DFEG pre/post-pass durations, MTU, address or port.
- Booking a contact (gated; nothing is reserved by this spec).

## Open questions (decisions needed from the owner; design 11)

> **Owner decision 2026-12-16: all defaults accepted** (OQ-1 to OQ-7 as written below). OQ-6 stays 'not used'. Availability checked the same day for the record: Reachability Analyzer works in eu-central-1 on this account; a dry-run `CreateNetworkInsightsPath` from the canary Lambda ENI to the receiver dataflow ENI on UDP 55888 was accepted; price 0.10 USD per analysis (https://aws.amazon.com/vpc/pricing/); the Ground Station-created ENI exists only during a contact and cannot be analysed beforehand. It remains an option if a step A or C plan looks surprising.

- **OQ-1** Run Step C right after Step B's verification, or only after the first successful contact
  after B (default: gated).
- **OQ-2** Keep the reverse UDP rule pair (instance egress to the endpoint SG, endpoint ingress from
  the instance SG) or drop it as a hardening after evidence (default: keep for the first contact).
- **OQ-3** Trust-policy form for the DFEG role: AWS-documented form with `aws:SourceArn`
  (default) versus `aws:SourceAccount` only for the first contact.
- **OQ-4** Whether to also tighten the async S3-recording role trust policy (separate change).
- **OQ-5** Whether to run Steps A and B in a single apply (default: separate applies).
- **OQ-6** Whether to add VPC Reachability Analyzer evidence (Lambda ENI to dataflow ENI, UDP 55888) (default: not used; creates analysis resources, availability unverified).
- **OQ-7** Provider behaviours confirmed only by the real plans: awscc DFEG replacement on `security_details`, dropped default egress on the new SG, mixed inline/standalone SG rules (default: confirm in the Step A and B plans, stop on surprise).
