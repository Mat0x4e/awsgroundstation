# Design: Split the Sync Path Security Group and the Reused DFEG IAM Role (D8)

Requirements: [`requirements.md`](requirements.md) (ids `R<n>.<m>`). Origin:
[`sync-receiver-ddx/design.md`](../sync-receiver-ddx/design.md) decision D8 and section 11 (deviation
rows 1 and 2). Labels: **[verified]** read in this account or in a cited AWS page during this
design (2026-12-16), **[doc]** AWS documentation not exercised here, **[practice]** observed on a
real contact in this project, **[assumed]** reasoned, not seen.

## 1. Overview

Today one SG and one IAM role serve two jobs each. The AWS pattern for a dataflow endpoint is two
SGs (the endpoint SG on the ENI Ground Station creates, the instance SG on our ENI that allows UDP
from the endpoint SG) and a role limited to what Ground Station needs to place that ENI. The target
state is that pattern.

The only part of the change that Ground Station can see is the DFEG, and the DFEG cannot be updated
in place: its role, SG and subnet are replacement-forcing properties [doc: CloudFormation reference,
section 6.2]. So the design isolates the DFEG replacement in one apply (Step B) between an additive
step (Step A: new SG, new rules, new role, canary moved to the endpoint SG, validated before the DFEG
is touched) and a cleanup step (Step C: old self rules and the ENI statements of the shared role
removed, gated on the first successful contact after B). The replacement is applied only with zero
sync contacts reserved, and the rollback for Step B stays possible until Step C because the old
role and old rules still exist.

**Technology stack (locked on approval):** Terraform (AWS provider `~> 5.0`, `awscc ~> 1.0` for the
DFEG), `aws_security_group` plus `aws_vpc_security_group_{ingress,egress}_rule`, `aws_iam_role` /
`aws_iam_role_policy`; pytest source-level guard; existing Python 3.12 canary Lambda (docstring
only); PowerShell and AWS CLI for read-only verification; no new runtime component.

## 2. Verified current state (read-only, 2026-12-16)

| Fact | Evidence |
|------|----------|
| SG `sg-0700b5a896be51fd0` `groundstation-noaa20-sync-receiver`: ingress UDP 55888 from itself; egress UDP 55888 to itself and TCP 443 to `0.0.0.0/0` | `aws ec2 describe-security-groups` |
| ENIs wearing it: primary `eni-045ba4957f3ae16b5` (`172.31.31.104`, instance `i-01c2d0e58332a7217`, device 0), dataflow ENI `eni-0a71e5b8e950329f7` (`172.31.23.74`, device 1), canary Lambda ENI `eni-0e14285a39c7204de` (type `lambda`). The X-ENI is absent between contacts | `aws ec2 describe-network-interfaces --filters group-id=...` |
| DFEG `da5e60d9-1bc2-42c5-8d8e-22bd379465a3`: one endpoint `groundstation-noaa20-demo-sync-endpoint`, address `172.31.23.74:55888`, MTU 1500, subnet `subnet-06696708fc235f51e`, SG `sg-0700b5a896be51fd0`, role `groundstation-noaa20-demo-groundstation-role`, `HEALTHY`, pre/post-pass 120 s / 120 s | `aws groundstation get-dataflow-endpoint-group` |
| Role `groundstation-noaa20-demo-groundstation-role`: trust = `groundstation.amazonaws.com` with NO conditions; one inline policy: `s3:PutObject` + `s3:GetBucketLocation` on the reception bucket, `kms:Encrypt/Decrypt/GenerateDataKey*` on the pipeline key, EC2 ENI create/delete/permission actions on `network-interface/*`, `subnet/*`, `security-group/*` (account and region), three `Describe*` on `*` | `aws iam get-role`, `get-role-policy`; `infra/modules/security/main.tf:139-221` |
| The same role is also `S3RecordingConfig.roleArn` of the async mission profile | `infra/modules/mission_profile/main.tf:80`; `infra/main.tf:97` and `:198` |
| Mission profile `2e719f99-...` edge goes to config `dataflow-endpoint/fa7724f4-...` whose data is only `dataflowEndpointName = groundstation-noaa20-demo-sync-endpoint`, `dataflowEndpointRegion = eu-central-1`. No DFEG id or ARN is referenced; Terraform's only reference is `local.dataflow_endpoint_name` | `aws groundstation get-config`, `get-mission-profile`; `infra/modules/sync_pipeline/groundstation.tf` |
| X-ENI behaviour on contact #10 (CloudTrail, `invokedBy groundstation.amazonaws.com`, session `AWSGroundStationSession` of the shared role): `CreateNetworkInterface` and `CreateNetworkInterfacePermission` at 10:56:06 UTC, `DescribeSubnets` at 10:56:07, `DeleteNetworkInterface` at 11:27:39. Contact AOS 11:10:44, PREPASS 11:00:44, post-pass end 11:23:45. Create request: `subnetId`, description "AWS GroundStation X-ENI", `groupSet` = the SG, no tags. Same pattern on #8 (2026-11-22) and #9 (2026-11-26) | `aws cloudtrail lookup-events` (event id `c5158164-3061-3b53-8ca8-d200df67d5c2`) |
| No assumption of the role by Ground Station at DFEG creation (no GS-invoked ENI event at the CreateDataflowEndpointGroup times 2026-11-18/19). Role use is at contact time only | `aws cloudtrail lookup-events` |
| No sync contact `SCHEDULED`/`SCHEDULING`/`PREPASS`/`PASS`/`POSTPASS` for the next 6 days | `aws groundstation list-contacts` 2026-12-16 ~11:48 UTC |
| Canary is deployed (`enable_network_canary = true` in effect: Lambda ENI exists) | ENI list above |

## 3. Decisions

- **D-1 Two SGs, not three.** One endpoint SG and one instance SG (the existing resource, worn by
  both instance ENIs). A third SG that separates the primary ENI from the dataflow ENI was
  considered and rejected: the instance SG's only UDP ingress is sourced from the endpoint SG, so
  `eth0` (public EIP) is not exposed; a third SG adds a resource and a rule set for no exposure
  reduction.
- **D-2 Reverse UDP pair kept for the first contact (OQ-2).** AWS's example gives the endpoint SG
  only an egress rule and the instance SG only an ingress rule, relying on stateful tracking for
  replies. Security groups are stateful: responses to inbound traffic are allowed out regardless of
  outbound rules [verified: EC2 "security group connection tracking"]. The idle timeout for a flow
  that has seen traffic in one direction only is 30 s by default [verified, same page]. Today's
  self rules allow both directions explicitly and that configuration carried 1 219 512 packets on
  #10 [practice]. To keep the proven bidirectional semantics, the design keeps one UDP rule in each
  direction (instance egress to the endpoint SG, endpoint ingress from the instance SG). It is a
  narrowing of today's rules (peer = the other SG, not "self") and a small additive deviation from
  the AWS example; dropping it is a later hardening decided with evidence.
- **D-3 Canary wears the endpoint SG.** The canary stands in for the X-ENI, so it must carry the SG
  the X-ENI will carry. Today it wears the shared SG, which would make the replay prove only the old
  self rules.
- **D-4 Trust policy in the AWS-documented form, wildcard id.** `aws:SourceAccount` and
  `ArnLike aws:SourceArn = ...:dataflow-endpoint-group/*` [doc: "Use AWS Ground Station Dataflow
  endpoint groups", Example Trust Policy]. The page says the endpoint id does not exist at creation,
  so `*` is used and "this can be updated after creation to use the endpoint resource id". In
  Terraform that update is circular (role trust would depend on the DFEG id, the DFEG on the role
  ARN) and the id changes on every replacement, so the wildcard in our own account is kept.
  Residual risk: the condition is evaluated only at contact time (section 8.2 row 1, OQ-3).
- **D-5 Permissions scoped by ARN and `ec2:Region`, not by resource-attribute conditions.** The
  Service Authorization Reference lists these facts [verified]: `CreateNetworkInterface` needs
  `network-interface` (conditions `ec2:Region`, `ec2:NetworkInterfaceID`, tag keys), `subnet`
  (`ec2:SubnetID`, `ec2:Vpc`, `ec2:Region`...) and `security-group` (`ec2:SecurityGroupID`,
  `ec2:Vpc`, `ec2:Region`...); `DeleteNetworkInterface` has only the `network-interface` resource
  type; `CreateNetworkInterfacePermission` / `DeleteNetworkInterfacePermission` act on
  `network-interface`; the three `Describe*` actions have no resource type and only `ec2:Region`.
  So `Create` is scoped to the exact subnet ARN and exact endpoint SG ARN plus `network-interface/*`
  in account and region; the others to `network-interface/*` in account and region; the Describes to
  `*` with `StringEquals ec2:Region`. Attribute conditions such as `ec2:Subnet` / `ec2:Vpc` on
  `network-interface` actions were considered and **not** adopted: they cannot be exercised before a
  contact (the simulator only evaluates the context entries one supplies), the gain is small in a
  single-purpose account region, and a wrong key means a FAILED contact.
- **D-6 All seven actions kept.** The AWS example role lists seven actions
  (Create/Delete ENI, Create/Delete ENI permission, DescribeSubnets/Vpcs/SecurityGroups). Contact
  #10 showed four being called (Create, CreatePermission, DescribeSubnets, Delete); the other three
  (DeleteNetworkInterfacePermission, DescribeVpcs, DescribeSecurityGroups) may be used on paths
  that one contact does not take. Removing them on a one-contact sample is the same kind of guess
  that failed on #8, so all seven stay, narrowed by scope.
- **D-7 DFEG replaced destroy-then-create (Terraform default), not `create_before_destroy`.**
  Endpoint names need not be unique and a group in use is reserved as a whole [verified: "Use AWS
  Ground Station Dataflow endpoint groups", Tip]. Overlapping two groups with the same name and
  address would leave "which group serves a contact" undefined. With zero reserved contacts
  (R4) a short gap with no group is harmless; the first `list-contacts` after the apply proves the
  new group is offered (the "0 contacts" lesson: offers depend on the endpoint name existing).
- **D-8 Staged applies A, B, C; C gated.** A and C are invisible to Ground Station and reversible;
  B is the only step Ground Station sees. A creates the role in advance (IAM propagation, the
  `terraform-aws` skill "IAM propagation" lesson) and validates the new SG pair with the canary
  before the DFEG moves. C is gated on the first successful contact after B so that the old rules
  and the old role statements remain available for a rollback of B (OQ-1, OQ-5).
- **D-9 Role location.** The DFEG role is defined in `infra/modules/sync_pipeline/iam.tf` (the module
  already holds its dedicated roles and the SG and DFEG), uses `var.account_id` and the existing
  `data.aws_region.current`; `groundstation_role_arn` is removed from the sync module interface and
  from the root `module "sync_pipeline"` call. The shared role stays in `modules/security` (async
  S3 recording).

## 4. Components and changes

| Path | Status | Change | Step | Req |
|------|--------|--------|------|-----|
| `infra/modules/sync_pipeline/ec2.tf` | change | new `aws_security_group.dataflow_endpoint` + 2 standalone rules; `aws_security_group.receiver` inline rules: add ingress UDP from endpoint SG and egress UDP to endpoint SG (A), remove the two `self` rules (C); DFEG: `role_arn = aws_iam_role.dfeg.arn`, `security_group_ids = [aws_security_group.dataflow_endpoint.id]` (B); comments | A, B, C | R1 R3 |
| `infra/modules/sync_pipeline/iam.tf` | change | `aws_iam_role.dfeg`, `aws_iam_role_policy.dfeg` (section 5.3) | A | R3 |
| `infra/modules/sync_pipeline/network_canary.tf` | change | `security_group_ids = [aws_security_group.dataflow_endpoint.id]`; header comment "endpoint SG" | A | R2 |
| `infra/modules/sync_pipeline/variables.tf` | change | remove `groundstation_role_arn` | B | R3 |
| `infra/main.tf` | change | remove `groundstation_role_arn` from `module "sync_pipeline"` (the line at `infra/main.tf:198`); async `module "mission_profile"` unchanged | B | R3 |
| `infra/modules/sync_pipeline/outputs.tf` | optional | outputs `dataflow_endpoint_sg_id`, `receiver_sg_id`, `dfeg_role_arn` for the verification scripts | A | R6 |
| `infra/modules/security/main.tf` | change | remove statements `DataflowEndpointEni` and `DataflowEndpointDescribe` from `aws_iam_role_policy.groundstation` | C | R3 R8 |
| `lambdas/network_canary/handler.py` | docstring only | "receiver SG" -> "endpoint SG" (no logic change) | A | R2 |
| `tests/test_sync_sg_role_split.py` | new | source-level guard (section 12) | A, B, C | R9 |
| `docs/*`, skills, `.kiro/steering/aws-knowledge.md` | change | section 13 | after C | R11 |

Unchanged on purpose: mission profile, every `awscc_groundstation_config`, the instance, both
ENIs, the EIP and association, KMS, buckets, the state machine, Lambdas other than the canary's
SG, the aggregation chain, the shared role's S3 and KMS statements.

## 5. Detailed design

### 5.1 Target rules (port = `var.receiver_wan_port`, 55888)

| SG | Direction | Protocol, port | Peer | Why | Source |
|----|-----------|----------------|------|-----|--------|
| endpoint SG | egress | UDP 55888 | instance SG | the X-ENI sends the DTLS stream to the dataflow ENI | [doc] dataflows.vpc-configuration "VPC configuration with a dataflow endpoint" (the example uses `10.0.0.0/8`; a SG reference is narrower) |
| endpoint SG | ingress | UDP 55888 | instance SG | reverse path kept per D-2 (not in the AWS example) | D-2 |
| endpoint SG | any other | none | | the X-ENI does not initiate anything else | |
| instance SG | ingress | UDP 55888 | endpoint SG | AWS "Security Group 1": allow UDP from Security Group 2 on the endpoint port | [doc] same page |
| instance SG | egress | UDP 55888 | endpoint SG | reverse path (D-2) | D-2 |
| instance SG | egress | TCP 443 | `0.0.0.0/0` | SSM, S3, KMS, CloudWatch over the EIP; unchanged | `ec2.tf` today |
| instance SG | ingress | no other rule (no inbound 22, 80, 443) | | R2.6 of the DDX spec | |

The project learned earlier that the dataflow endpoint SG is not the Agent pattern (Ground Station
prefix list, public IPs); this design stays in the endpoint pattern and never uses the prefix list
(`aws-ground-station` skill, entry "Security Group Is NOT the Agent Pattern"). The AWS page itself
says the Agent pattern uses the `com.amazonaws.global.groundstation` prefix list and the endpoint
pattern an SG-to-SG reference [verified, same page].

### 5.2 Terraform shape (sketch, ASCII only; the `terraform` agent owns the real code)

```hcl
resource "aws_security_group" "dataflow_endpoint" {
  name        = "${var.project_name}-sync-dataflow-endpoint"
  description = "Ground Station dataflow endpoint ENI (X-ENI) and canary - UDP to the receiver SG only"
  vpc_id      = data.aws_vpc.default.id
  tags        = merge(var.tags, { Name = "${var.project_name}-sync-dataflow-endpoint", Service = "sync-pipeline" })
}

resource "aws_vpc_security_group_egress_rule" "endpoint_to_receiver" {
  security_group_id            = aws_security_group.dataflow_endpoint.id
  referenced_security_group_id = aws_security_group.receiver.id
  ip_protocol = "udp"
  from_port   = var.receiver_wan_port
  to_port     = var.receiver_wan_port
  description = "DTLS stream from the endpoint ENI to the receiver ENI"
}
# aws_vpc_security_group_ingress_rule.endpoint_from_receiver: the reverse pair (D-2)

# aws_security_group.receiver keeps INLINE rules (existing style, no state migration):
#   ingress { security_groups = [aws_security_group.dataflow_endpoint.id] udp 55888 }   # step A
#   egress  { security_groups = [aws_security_group.dataflow_endpoint.id] udp 55888 }   # step A
#   egress  { 443 to 0.0.0.0/0 }                                                        # kept
#   the two self = true blocks stay in A and are removed in C
```

No dependency cycle: the endpoint SG has no rule dependencies; the instance SG's inline rules
depend on the endpoint SG id; the two standalone rules depend on both SGs. Inline rules are kept on
the instance SG on purpose: converting them to standalone resources would need a state migration
and, because `ingress`/`egress` are optional-and-computed on `aws_security_group`, would leave the
old inline rules in AWS untracked. The AWS provider docs warn against mixing inline and standalone
rules on the SAME group; here each SG uses one style. **[doc, not re-read here]**: the provider
removes the default allow-all egress when it creates a SG in a VPC; the Step A plan must show the
endpoint SG without it (finding if not). The `description` of `aws_security_group.receiver` is
immutable and not touched (ASCII rule applies to the new SG: EC2 `GroupDescription` is ASCII only,
`terraform-aws` skill).

DFEG (step B):

```hcl
security_details = {
  role_arn           = aws_iam_role.dfeg.arn
  security_group_ids = [aws_security_group.dataflow_endpoint.id]
  subnet_ids         = [data.aws_subnets.default.ids[0]]
}
```

### 5.3 DFEG role

`aws_iam_role.dfeg`, name `${var.project_name}-${var.environment}-groundstation-dfeg-role`,
ASCII description. Trust [doc]:

```json
{ "Effect": "Allow", "Principal": { "Service": "groundstation.amazonaws.com" },
  "Action": "sts:AssumeRole",
  "Condition": {
    "StringEquals": { "aws:SourceAccount": "<account>" },
    "ArnLike": { "aws:SourceArn": "arn:aws:groundstation:<region>:<account>:dataflow-endpoint-group/*" } } }
```

Policy (account `A`, region `R`, subnet ARN `S`, endpoint SG ARN `G`), per D-5 and D-6:

| Sid | Actions | Resource | Condition |
|-----|---------|----------|-----------|
| `CreateEni` | `ec2:CreateNetworkInterface` | `arn:aws:ec2:R:A:network-interface/*`, `S`, `G` | none |
| `EniPermissions` | `ec2:CreateNetworkInterfacePermission`, `ec2:DeleteNetworkInterfacePermission` | `arn:aws:ec2:R:A:network-interface/*` | none |
| `DeleteEni` | `ec2:DeleteNetworkInterface` | `arn:aws:ec2:R:A:network-interface/*` | none |
| `Describe` | `ec2:DescribeSubnets`, `ec2:DescribeVpcs`, `ec2:DescribeSecurityGroups` | `*` (no resource-level support) | `StringEquals ec2:Region = R` |

Compared with the role it replaces on the DFEG path: S3 and KMS statements are gone (they stay on
the shared role for the async path), `Delete*` no longer lists the subnet and SG resource types
(not resource types of that action [verified]), the Creates are pinned to the exact subnet and
endpoint SG instead of `subnet/*` and `security-group/*`, and the trust gains both confused-deputy
conditions. Checkov: `CKV_AWS_*` for `Resource: "*"` on Describe is justified in a comment
(Describe actions do not support resource-level permissions).

**Not changed:** the account-level service-linked role
`AWSServiceRoleForGroundStationDataflowEndpointGroup` (Ground Station's own `ec2:DescribeAddresses`
and `ec2:DescribeNetworkInterfaces`, [verified: "Use service-linked roles for Ground Station"]); it
exists and is independent of our role.

### 5.4 Canary

Only the SG changes (`network_canary.tf`) plus docstrings. The handler and the packaged
`clienthello_contact9.bin` are unchanged. With the endpoint SG, an invocation proves: endpoint SG
egress allows the UDP to the dataflow ENI, the instance SG ingress allows the endpoint SG, and the
DDX reply returns (tracking, or the reverse pair). It cannot prove that Ground Station's X-ENI is
placed correctly (section 8.2 row 1).

## 6. Replacement analysis and dependency on contacts

### 6.1 Contacts

- A contact uses the DFEG for its whole life: the X-ENI is created about 14.6 minutes before AOS
  and deleted about 4 minutes after the post-pass end (#10: 10:56:06 to 11:27:39 UTC, about 31.5
  minutes) [verified from CloudTrail]. While any resource of a group is in use the whole group is
  reserved [verified, "Use AWS Ground Station Dataflow endpoint groups"].
- **Not verified**: what Ground Station does with a reserved contact whose DFEG is deleted and
  re-created, or whose DFEG role/SG changes. `DeleteDataflowEndpointGroup` documents no
  precondition and no behaviour for reserved contacts [verified: API reference lists only
  `DependencyException`, `InvalidParameterException`, `ResourceNotFoundException`]. Therefore the
  rule is conservative: zero reserved sync contacts (R4.1), checked at plan time and right before
  the apply, plus a 60-minute margin after the post-pass end of any past contact.
- The mission profile is NOT affected by the DFEG replacement: it reaches the DFEG through the
  dataflow-endpoint config by endpoint **name and region** only [verified live]. The sync-receiver-ddx
  note "replaces the DFEG and touches the mission profile (unverified)" is resolved: it does not.
  Offers for the profile depend on a group with that endpoint name existing (lesson of the "0
  contacts" defect), hence the `list-contacts` check after B.
- Async contacts do not use the DFEG; Steps A and B do not affect them. Step C edits the shared
  role's policy, which the async S3 delivery uses: the freeze for C covers all profiles (R4.4).
  Statement removal is a single atomic policy write; the S3 and KMS statements are untouched.

### 6.2 What changes in place and what is replaced

| Resource | Step | Effect | Basis |
|----------|------|--------|-------|
| `aws_security_group.dataflow_endpoint` + 2 rules | A | **create** | new |
| `aws_iam_role.dfeg`, `aws_iam_role_policy.dfeg` | A | **create** | new |
| `aws_security_group.receiver` | A (add rules), C (remove self rules) | **in place** (rule add / revoke; no `forces replacement`: only the immutable `description` and `name`/`vpc_id` would) | provider behaviour; confirmed by the real plan |
| `aws_lambda_function.network_canary` | A | **in place** (`vpc_config`; Lambda re-creates its Hyperplane ENI with the new SG) | provider behaviour |
| `awscc_groundstation_dataflow_endpoint_group.receiver` | B | **REPLACED** (`-/+`): `security_details.role_arn` and `security_group_ids` are "Update requires: Replacement", as are `EndpointDetails`, pre-pass and post-pass durations; only `Tags` update without interruption [doc: CloudFormation `AWS::GroundStation::DataflowEndpointGroup` and `SecurityDetails` pages]. The new group gets a new id and ARN | confirmed by the real plan |
| `module.security.aws_iam_role_policy.groundstation` | C | **in place** | |
| `awscc_groundstation_config.dataflow_endpoint`, `...mission_profile.noaa20_sync`, other configs | none | **no change** (name and region only) | verified live |
| `aws_instance.receiver`, ENIs, attachment, EIP, association | none | **no change** (the instance keeps referencing the instance SG, the same resource; its `vpc_security_group_ids` value is unchanged) | |
| Output `dataflow_endpoint_group_arn` | B | changes (known after apply) | |

If the Step A or C plan shows `aws_instance` or an ENI as changed, or Step B shows anything besides
the DFEG, that is a finding (R5.4).

## 7. Apply-order plan and expected `terraform plan` shape

Every step: branch and PR for the code; `terraform validate`, `fmt -check`, Checkov, full pytest;
`terraform` agent produces the plan (plan-only; one `terraform init` at a time, shared plugin cache);
the orchestrator shows the summary; the owner agrees; save `$env:TEMP\d8-<step>.approved.tfplan`;
one unchained `terraform apply <file>`; delete the plan file; re-plan = "No changes"; verify by
evidence. If a saved plan ever fails with "Provider produced inconsistent final plan" the owner
runs a fresh apply (not expected here: no `latest_version` chain).

### Step A - additive (invisible to Ground Station)

Expected plan: **5 to add, 2 to change, 0 to destroy**.

- add: `aws_security_group.dataflow_endpoint`, 2 `aws_vpc_security_group_*_rule`,
  `aws_iam_role.dfeg`, `aws_iam_role_policy.dfeg`;
- change in place: `aws_security_group.receiver` (new ingress and egress rule; old `self` rules
  still present), `aws_lambda_function.network_canary` (`vpc_config`);
- no change: DFEG, instance, ENIs, EIP, mission profile, configs.

Verify (read-only, then DR-2 part 1, section 8.3): SG rules read back; canary replay pass; cold
start; FAILED path. Rollback: revert the commit, re-plan (destroys the five new resources, restores
canary SG and instance rules), apply after agreement. Window: any time with no sync contact in
progress (the instance may be running only during a contact; the SG rule add does not interrupt
tracked flows [verified: rule changes do not interrupt tracked connections]).

### Step B - DFEG swap (the only step Ground Station sees)

Expected plan: **1 to add, 0 to change, 1 to destroy** (the DFEG `-/+`; `forces replacement` on
`endpoint_details`), plus the output.

Preconditions (R4): no sync contact reserved, re-checked immediately before the apply; Step A
verified; IAM role older than a few minutes (propagation); SSO fresh. Terraform principal needs
`iam:PassRole` (admin).

Verify: `get-dataflow-endpoint-group` on the new id: `HEALTHY`, role and SG ids, endpoint name,
address `172.31.23.74:55888`, MTU 1500, 120/120; `list-dataflow-endpoint-groups` shows exactly one
group; `scripts/gs_list_sync_contacts.ps1` returns offers; `iam simulate-principal-policy`; canary
pass again; `terraform plan` = No changes. Then the "no booking until verified" rule (R4.3) ends.
Rollback: revert the commit, re-plan (DFEG replaced back to the old role and SG, both still
present), apply after agreement; again only with zero reserved contacts. Failure mid-apply (destroy
done, create failed): the state has no DFEG; fix the cause (role propagation, naming) and re-apply;
there is no reserved contact by precondition, so no pass is lost.

### Step C - cleanup (gated, OQ-1)

Expected plan: **0 to add, 2 to change, 0 to destroy**: `aws_security_group.receiver` (the two
`self` rules removed), `module.security.aws_iam_role_policy.groundstation` (statements
`DataflowEndpointEni` and `DataflowEndpointDescribe` removed). Gate (R8): the first contact after B
`COMPLETED` with the section 8.4 evidence. Freeze for all profiles (R4.4). Verify: policy
simulation shows the shared role still `allowed` for `s3:PutObject` on the reception bucket and
`kms:GenerateDataKey` on the key, and `implicitDeny` for the ENI actions; rule read-back shows no
self rule; the next canary pass; re-plan No changes. Rollback: revert, re-plan, apply (restores
rules and statements; the DFEG on the new role is unaffected).

## 8. Validation before the next paid contact (DR-2, reusing the DR-1 procedure)

Rule: [`delegation-and-safety.md`](../../steering/delegation-and-safety.md) "Dry runs: as close to
live conditions as possible". Procedure reused from
[`docs/SYNC_DRY_RUN.md`](../../../docs/SYNC_DRY_RUN.md) "2026-12-11 -- DR-1" (real `receiver_arm`
from `stopped`, real canary, real state machine, FAILED-path variant, evidence checks) and its
deviation table in [`docs/CONTACTS.md`](../../../docs/CONTACTS.md) "Dry run DR-1". DR-2 is shorter
because this change does not touch the DDX, the listener, the boot order or the data path behind
the loopback; the DR-1 steps that exercise those (injection, rate test, tag behaviours, alarm
paths) are not repeated and the reason is recorded.

### 8.1 What DR-1 steps are reused and what is dropped

| DR-1 step | DR-2 | Reason |
|-----------|------|--------|
| 14.1 cold starts x3 | **1 cold start** after A and again after B (instance SG attachments and HTTPS egress are what changed) | boot ordering and route flip are not touched; the 3-cycle variance study was for the new receiver |
| 14.2 ClientHello replay + closed-port control | **kept**, after A and after B, from the endpoint SG | the point of the change |
| 14.3 injection + COMPLETED path | dropped | loopback and aggregation untouched |
| 14.4 FAILED path (`outcome = failed`) | **kept once after A** | proves instance SG HTTPS egress to S3/KMS under the new SG (evidence upload) without a Batch job |
| 14.5 tag behaviours, 14.6 alarm paths | dropped | not on the changed path |
| 14.7 discovery | dropped | no new unknowns on that path |
| 14.8 termination | kept | instance `stopped`, no running execution |

### 8.2 Deviation table (copy to `docs/CONTACTS.md` BEFORE the run, R6.1)

| # | Deviation from a live contact | How it is validated otherwise | Residual |
|---|-------------------------------|-------------------------------|----------|
| 1 | Ground Station's assumption of the new role (trust conditions `aws:SourceAccount`, `aws:SourceArn`) and the X-ENI creation cannot be triggered before a contact (CloudTrail: role use only at contact time) | Trust policy equal to the AWS example form; `iam get-role`; `simulate-principal-policy` of the seven actions (permissions only; trust and condition keys are not evaluated by it); CloudTrail precedent of #8, #9, #10 gives the exact calls and request shape (`subnetId`, `groupSet`, no tags) the policy was written against | **Real.** Evaluation of the trust conditions and of the scoped ARNs at contact time. Failure mode: contact `FAILED` before AOS with no X-ENI (contacts #8 and #9 ended FAILED unbilled [practice]; AWS does not state it). Handled by the evidence path and the rollback R7 |
| 2 | The canary is a Lambda Hyperplane ENI, not the X-ENI | Same subnet, same SG (endpoint SG) as the X-ENI will wear, same destination and port; CloudTrail shows the X-ENI's `groupSet` is the DFEG's SG list | The X-ENI's own placement is row 1; no other residual |
| 3 | No real long flow: tracking behaviour over minutes with the reverse pair and the 30 s idle timeout is not exercised | Reverse pair kept (D-2); under the old self rules the same bidirectional semantics carried #10 (1.2 M packets, 0 drops) [practice] | Low. Same semantics, narrower peers |
| 4 | No real Ground Station DTLS client in DR-2 (canary replays the recorded ClientHello) | The real handshake and DDX framing were validated live on #10; this change alters only which sources may reach UDP 55888 | None new, except row 1 |
| 5 | PREPASS and the state machine are started by direct invocation, not EventBridge | As DR-1 row 4 (event shape derived from the rule transformers; rules matched with `test-event-pattern` on #10) | None new |
| 6 | Contact id `dryrun-...` | Same code path as DR-1 | None |
| 7 | Step C removes the ENI statements from the role the async path uses; no async contact is exercised | `simulate-principal-policy`: S3 `PutObject` on the reception bucket and KMS actions remain `allowed` | Low. The next async contact is the live proof |
| 8 | Start state, principals, roles, Lambda, SSM, KMS, subnet, instance | Identical to live: `stopped` start, real `receiver_arm`, real roles | None |

The residual of row 1 is the honest ceiling of this dry run. It is stated to the owner before any
booking (R6.5). The mitigation that reduces its cost is procedural: the first contact after B is
watched at PREPASS (X-ENI creation visible in CloudTrail about 14 minutes before AOS; DFEG state
and `AWSGroundStationSession` events), and the rollback is a single reviewed apply.

### 8.3 Steps

1. **P0 preflight.** `list-contacts` (sync profile; all profiles before C) empty of the R4.1 states;
   `terraform plan` = No changes on `main`; receiver `stopped`; SSO fresh; deviation table copied to
   `docs/CONTACTS.md` and committed first.
2. **After Step A.** (a) `describe-security-group-rules` for both SGs: matches section 5.1 (old self
   rules still present until C). (b) Canary `dtls_replay` -> `pass`, 48-byte HelloVerifyRequest,
   source `172.31.23.74:55888`, a few ms (DR-1: 5.2 ms); closed-port control `no_reply`. (c) Real
   `receiver_arm` cold start with `dryrun-D8-A1`: C1-C7 pass, time-to-ready near 89 s (DR-1: 88.6 s;
   investigate above 120 s). (d) FAILED path: state machine with `outcome = failed` for
   `dryrun-D8-A2`: evidence, raw and cadu in S3 with fresh timestamps, instance `stopped`, no Batch
   job, SNS received. (e) Role: `get-role` trust, `simulate-principal-policy` (R3.4).
3. **Step B (section 7)**, then the verification list of Step B and one more canary replay and cold
   start (`dryrun-D8-B1`), instance left `stopped`.
4. **Close.** DR-2 run log appended to `docs/SYNC_DRY_RUN.md`; `docs/CONTACTS.md` results per row;
   residuals stated to the owner; acknowledgement recorded.

### 8.4 Evidence expected from the first contact after Step B (gate for Step C)

CloudTrail: `CreateNetworkInterface` + `CreateNetworkInterfacePermission` by `AWSGroundStationSession`
of the **new** role about 14-15 minutes before AOS, `DeleteNetworkInterface` after the post-pass,
with `groupSet` = endpoint SG; `describe-contact` `COMPLETED`; `ddx-streamStatuses.json`
`wanPacketsReceived > 0`, `segment.json` packets = frames with 0 drops; frames in S3. An
`AccessDenied` on the Create calls, or no X-ENI, is the R7.3 case.

## 9. Failure modes

| Failure | Detected by | Class | Caller / operator gets | Logged |
|---------|-------------|-------|------------------------|--------|
| Plan shape differs from section 7 | plan review | blocks the step | finding, no apply | plan summary |
| Contact reserved at apply time | R4.1 recheck | blocks B (and C) | step rescheduled | conversation |
| SG default egress left on the endpoint SG | plan / rule read-back | fix before B | finding | plan |
| Dependency cycle | `terraform validate` | fix before plan | validate error | |
| DFEG create fails after destroy (role not propagated, name clash) | apply error | recoverable by re-apply (no contact reserved) | apply error | Terraform output |
| New DFEG not `HEALTHY` or no offers | post-B verification | rollback (R7.1) or fix | owner decides | CLI output |
| Trust or scoped policy wrong at contact time | contact `FAILED`, no X-ENI, `AccessDenied` in CloudTrail | rollback of B; Step C not applied | evidence bundle, SNS | CloudTrail, contact `errorMessage` |
| Canary `no_reply` after A | DR-2 step 2b | fix rules before B | finding | canary result |
| Instance cannot reach SSM or S3 after A | cold start fails SSM Online or FAILED-path upload | revert A | finding | Lambda log |
| Stale cleanup removes a still-needed statement (C) | policy simulation; next async contact | revert C | finding | |
| Terraform provider memory (32-bit build) | plan crash | `windows_amd64` build, not a retry | | |

## 10. Well-Architected alignment

| Pillar | How the design meets it |
|--------|-------------------------|
| Security | SEC05-BP02 (control traffic flow within network layers, <https://docs.aws.amazon.com/wellarchitected/latest/framework/sec05-bp02.html>): UDP 55888 reachable only from the endpoint SG, no self-referencing "anyone wearing this SG" rule; SEC03-BP02 (grant least privilege, <https://docs.aws.amazon.com/wellarchitected/2023-04-10/framework/sec_permissions_least_privileges.html>): DFEG role has no S3 or KMS, exact subnet and SG ARNs for Create, `ec2:Region` on Describes; confused-deputy protection on the trust policy; the async role loses its ENI rights (C) |
| Reliability | One replacement, isolated; additive step validated first; rollback available until C; no change while a contact is reserved; the reverse rule pair preserves the proven stateful behaviour |
| Operational excellence | Three small reviewed applies with predicted plan shapes; dry run with a written deviation table; read-back evidence per step; CloudTrail-based gate for C; docs and register updated |
| Performance efficiency | No data-path change (same ENIs, same port, same MTU); canary latency compared with DR-1 |
| Cost optimization | SGs and roles are free; no new compute; the dry run uses a few instance minutes and no Batch job; Reachability Analyzer not used by default |
| Sustainability | No new always-on resource |

Deviation register effect (sync-receiver-ddx design 11.3): row 1 (shared SG) and row 2 (reused DFEG
role) become **resolved by this spec** at Step B (row 2 fully at C for the async role's leftover
rights). Rows 3 to 10 are untouched.

## 11. Open questions

> **Owner decision 2026-12-16: all defaults accepted** (OQ-1 to OQ-7 as written below). OQ-6 stays 'not used'. Availability checked the same day for the record: Reachability Analyzer works in eu-central-1 on this account; a dry-run `CreateNetworkInsightsPath` from the canary Lambda ENI to the receiver dataflow ENI on UDP 55888 was accepted; price 0.10 USD per analysis (https://aws.amazon.com/vpc/pricing/); the Ground Station-created ENI exists only during a contact and cannot be analysed beforehand. It remains an option if a step A or C plan looks surprising.

- **OQ-1 Step C timing.** Default: after the first successful contact after B, so a failed first
  contact can be rolled back to the old role and rules. Alternative: right after B's verification
  (cleaner sooner, rollback then re-adds statements).
- **OQ-2 Reverse UDP pair.** Default: keep for the first contact. A stricter AWS-example shape drops
  the instance egress UDP rule and the endpoint ingress rule and relies on tracking. Hardening
  needs evidence (a contact with no change in drops) and the owner's decision.
- **OQ-3 Trust form.** Default: with `aws:SourceArn` (AWS-documented). The condition is only
  evaluated at contact time; a mismatch ends a contact FAILED. `aws:SourceAccount`-only for the first
  contact is the lower-risk alternative.
- **OQ-4 Async S3-recording role trust.** AWS shows `aws:SourceAccount` and
  `aws:SourceArn = ...:config/s3-recording/<id>` conditions for it [doc, "Amazon S3 Recording
  Config"]; ours has none. Out of scope here; propose a separate small change (its own plan and an
  async contact to prove it).
- **OQ-5 One apply for A+B.** Default: separate. Combining them loses the canary check on the new SG
  pair before the DFEG moves.
- **OQ-6 Scope of the reachability evidence.** Whether to add a VPC Reachability Analyzer path
  (Lambda ENI -> dataflow ENI, UDP 55888) as extra read-style evidence; it creates analysis
  resources and was not verified to be available or permitted in this account. Default: not used.
- **OQ-7 Provider behaviours to confirm with the real plan** (not read from the provider schema in
  this session): the `awscc` DFEG shows `forces replacement` on `security_details`; the AWS provider
  strips the default egress of the new SG; mixed inline/standalone styles across two SGs plan
  cleanly. Any deviation is a finding for the plan review, not a design change.

## 12. Tests and guards - R9

- `tests/test_sync_sg_role_split.py` (agent: `python`; reads sources, no AWS call), anchored on
  `Path(__file__).resolve().parents[1]` with a non-empty scan assertion (steering rule "Test Guards"):
  - the DFEG block references `aws_security_group.dataflow_endpoint` and `aws_iam_role.dfeg.arn` and
    does not contain `var.groundstation_role_arn`; the module has no `groundstation_role_arn`
    variable after B;
  - after C the instance SG block has no `self = true`; the canary block references the endpoint SG
    and not `aws_security_group.receiver`;
  - the `dfeg` policy JSON (parsed from the `jsonencode` HCL by a small extractor, or by rendering
    through `terraform show -json` on a saved plan in CI-less local use) has no action starting
    with `s3:` or `kms:` and no `"*"` action; the trust block contains `aws:SourceAccount` and
    `aws:SourceArn`;
  - **mutation checks recorded** (R9.1): re-adding `self = true`, pointing the DFEG back at the
    shared role, and adding `s3:*` to the DFEG policy each make a test fail. The tests are staged
    with the steps: the A-level assertions are active from A, the B and C assertions are added in
    their steps (a test that passes before its change exists is not allowed except as a marked
    skeleton).
- `tests/test_terraform_ascii.py` stays green (strict scope covers `sync_pipeline` and root).
- `tests/test_network_canary.py` unchanged and green (docstrings only).
- Integration is DR-2 (section 8); the evidence for each assertion is quoted in the run log.
- Unit tests cannot validate: trust-condition evaluation by Ground Station, X-ENI creation, SG
  semantics on a live flow. Those are row 1 and row 3 of section 8.2.

## 13. Documentation changes (after C; the DR-2 record and the deviation table earlier)

| Doc | Edit |
|-----|------|
| `docs/CONTACTS.md` | new entry "Dry run DR-2" with the deviation table (before the run) and results |
| `docs/SYNC_DRY_RUN.md` | DR-2 run log; the intro keeps the "partly superseded" banner |
| `docs/LESSONS_SYNC_FIRST_CONTACTS.md` | follow-up row "Split the shared receiver/DFEG security group..." status; lesson text lines 77-80 pointer ("self-referencing" superseded) |
| `docs/SYNC_PIPELINE.md` | "Receiver network" row: two-SG pattern, dedicated role; mark the self-referencing wording superseded |
| `docs/ARCHITECTURE.md` | sync receiver network box, if it draws the SG |
| `.kiro/skills/aws-ground-station/SKILL.md` | entry "Dataflow Endpoint -- Security Group Is NOT the Agent Pattern": correct section (two SGs), add X-ENI lifetime and the CloudTrail action set, replacement semantics, trust conditions; keep the old text as marked history |
| `.kiro/skills/terraform-aws/SKILL.md` | only if a Terraform gotcha is found (mixed inline/standalone SG rules, default egress, DFEG `-/+`) |
| `.kiro/specs/sync-receiver-ddx/` | NOT edited (locked); the register resolution is recorded in this spec and in `LESSONS_SYNC_FIRST_CONTACTS.md` |

## 14. Risks and unknowns

| Id | Item | State |
|----|------|-------|
| U1 | Evaluation of the trust conditions and scoped ARNs at contact time | Open; only a live contact shows it (OQ-3, rollback R7) |
| U2 | Behaviour of Ground Station for a reserved contact when its DFEG is replaced | Open, not documented; avoided by R4.1 |
| U3 | `awscc` DFEG replacement shape and provider SG default-egress behaviour | To confirm in the Step A and B plans (OQ-7) |
| U4 | Whether the X-ENI keeps the SG it was created with if the DFEG changes mid-contact | Irrelevant under R4.1 |
| U5 | The 3 actions not seen on #10 (DeleteNetworkInterfacePermission, DescribeVpcs, DescribeSecurityGroups) | Kept (D-6) |
| U6 | Whether a contact FAILED because of a missing X-ENI is billed | Not stated by AWS; #8 and #9 were unbilled [practice] |
| R1 | The first contact after B is the only full test of row 1 | Accepted, stated to the owner |
| R2 | A contact is reserved between plan and apply | R4.1 recheck right before the apply; no reservation by the operator during a step |
| R3 | `terraform apply` memory on the 32-bit build for the awscc provider | Known limit; use the 64-bit build if it occurs |

## 15. Traceability

| Requirement | Design sections |
|-------------|-----------------|
| R1 | 3 (D-1, D-2), 4, 5.1, 5.2 |
| R2 | 3 (D-3), 5.4, 8.3 |
| R3 | 3 (D-4 to D-6, D-9), 5.3 |
| R4 | 6.1, 7 |
| R5 | 6.2, 7 |
| R6 | 8 |
| R7 | 7, 8.4, 9 |
| R8 | 7 (Step C), 8.4 |
| R9 | 12 |
| R10 | 5.3, 7, 9 |
| R11 | 10, 13 |

## 16. Responses to a design review

None yet: this is the first revision.

## Sources

- AWS Ground Station User Guide: VPC configuration with a dataflow endpoint -
  <https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.vpc-configuration.html>
- Use AWS Ground Station dataflow endpoint groups (role, trust policy and role policy examples, names
  not unique, group reserved while in use) -
  <https://docs.aws.amazon.com/ground-station/latest/ug/how-it-works.dataflow-endpoint-group.html>
- Service-linked role for Ground Station -
  <https://docs.aws.amazon.com/ground-station/latest/ug/using-service-linked-roles.html>
- Config reference, S3 recording trust policy example -
  <https://docs.aws.amazon.com/ground-station/latest/ug/how-it-works.config.html>
- Troubleshoot DFEG health -
  <https://docs.aws.amazon.com/ground-station/latest/ug/troubleshooting-dfeg.html>
- DeleteDataflowEndpointGroup API -
  <https://docs.aws.amazon.com/ground-station/latest/APIReference/API_DeleteDataflowEndpointGroup.html>
- CloudFormation `AWS::GroundStation::DataflowEndpointGroup` and `SecurityDetails` (replacement) -
  <https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-groundstation-dataflowendpointgroup.html>,
  <https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-properties-groundstation-dataflowendpointgroup-securitydetails.html>
- EC2 security group connection tracking -
  <https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/security-group-connection-tracking.html>
- Service Authorization Reference for Amazon EC2 (resource types and condition keys) -
  <https://docs.aws.amazon.com/service-authorization/latest/reference/list_ec2.html>
- Well-Architected SEC05-BP02, SEC03-BP02 (links in section 10)
- Repo: `infra/modules/sync_pipeline/{ec2,groundstation,network_canary,iam,variables}.tf`,
  `infra/modules/security/main.tf`, `infra/modules/mission_profile/main.tf`, `infra/main.tf`,
  `docs/CONTACTS.md` (#10, DR-1), `docs/SYNC_DRY_RUN.md` (DR-1), `docs/LESSONS_SYNC_FIRST_CONTACTS.md`,
  `.kiro/skills/aws-ground-station/SKILL.md`, `.kiro/skills/terraform-aws/SKILL.md`,
  `.kiro/steering/delegation-and-safety.md`, `.kiro/steering/aws-knowledge.md`.
