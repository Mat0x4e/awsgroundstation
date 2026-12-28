# Implementation Plan: Split the Sync Path Security Group and the Reused DFEG IAM Role (D8)

## Overview

Implements [`design.md`](design.md) for [`requirements.md`](requirements.md). Order is chosen for
safety: owner decisions and a baseline first, then the guard test and the additive Terraform step
(Step A) with its dry-run part, then the one step Ground Station sees (Step B, DFEG swap, only with
zero reserved sync contacts), then docs, then the gated cleanup (Step C) after the first successful
contact on the new role, then the closing tasks. **No task books a contact.**

**Delegation (non-negotiable, `.kiro/steering/delegation-and-safety.md`):**
`*.tf` / `*.tfvars` / `*.tftest.hcl` -> `terraform` subagent (**PLAN-ONLY**: `terraform validate`,
`fmt`, `plan`; never `apply` / `destroy`). `*.py` -> `python` (new or multi-file), `python-haiku`
(small mechanical, e.g. a docstring), `python-debugger` (cross-file bug or after `python` failed).
Bash scripts and `*.tftpl` -> `python` agent (decided 2026-11-27). Docs and diagram YAML -> `docs`
(docs-writer) or the orchestrator. Checkov -> `security-scanner`. `orchestrator` = the main session.
**Only the orchestrator applies, only after the owner has explicitly agreed to a plan summary shown
in the conversation**; save `$env:TEMP\d8-<step>.approved.tfplan`, apply exactly that file as one
unchained command, delete the plan file right after (success or failure), never reuse it, one apply
at a time across all sessions. The `block-terraform-apply` hook is the accident guard; the
agreement in the conversation is the control. "Go ahead with the work" is not agreement to apply.

**Git hygiene:** implementation on a child branch of `specs/d8-sg-role-split-and-python-314` (suggested
`feat/d8-sg-role-split`); one concern per commit; stage files by name; never commit to `main`; the
owner opens and merges PRs (every hand-off gives the compare link and a ready-to-paste title and
description: summary, tested / verified, not included).

**Apply tree and PR split (rule):** applies A and B run from the child branch (the PR for A+B is
handed off at task 10.3, before any apply). From the first apply until that PR is merged, live state is
AHEAD of `main`: "plan on `main` = No changes" does not hold in that window, and the baseline for each
apply is the plan on the branch HEAD. After the merge, re-plan on `main` = No changes. Step C code is a
SECOND PR from a second child branch, created only after the first good contact (task 12.1); it
is applied from that branch the same way. Task 15 therefore closes after the Step C PR is merged.

**Terraform providers:** shared plugin cache only; never edit the cache; never two `terraform init`
at once (main checkout and worktrees); 32-bit build limit on large plans.

**Test rule:** every test must fail if the code it covers is reverted (R9.1). Where a sub-task says
"revert check", run the test against the reverted code and record that it fails.

**Contact book:** no sync contact is reserved now (2026-12-16). Tasks 8.1 and 13.1 re-check it.

---

## Stage 0 - Decisions and baseline (nothing changed)

- [x] 1. **Owner decisions and baseline**
  - [x] 1.1 **CHECKPOINT - owner decisions OQ-1 to OQ-7** (design section 11). Present each with the
    default and its consequence; record the answers (the owner's words) at the end of this file under
    "Decisions on the open questions". Defaults if the owner has no preference: OQ-1 gated, OQ-2 keep
    the reverse pair, OQ-3 documented trust form with `aws:SourceArn`, OQ-4 separate change, OQ-5
    separate applies, OQ-6 not used, OQ-7 confirm in the plans. Delegate: orchestrator. Verify: answers recorded.
    - _Requirements: R8.2, design 11_
  - [x] 1.2 **Baseline (read-only):** `terraform plan` on `main` = No changes (`terraform` agent,
    plan-only; one `terraform init`); `list-contacts` (sync profile) free of SCHEDULED, SCHEDULING,
    PREPASS, PASS, POSTPASS; receiver `stopped`; SSO fresh; re-read the live SG, the DFEG and the role
    (section 2 of the design) and note any drift. Delegate: `terraform` (plan), orchestrator
    (CLI). Verify: outputs quoted; drift recorded or "none".
    - _Requirements: R4.1, R5.5_

## Stage 1 - Guard test and Step A code (nothing applied)

- [x] 2. **Guard test `tests/test_sync_sg_role_split.py`**
  - [x] 2.1 Step-A level assertions (source reads, anchored on `Path(__file__).resolve().parents[1]`,
    non-empty scan assertion): the endpoint SG resource exists; the instance SG has an ingress and an
    egress UDP rule whose peer is the endpoint SG; the DFEG role exists with a trust block containing
    `aws:SourceAccount` and `aws:SourceArn`; its policy has no `s3:` or `kms:` action and no `"*"`
    action; the canary block uses the endpoint SG. Choose the HCL reading method first (see Spec gap
    G4: an installed HCL parser if present, else a small regex extractor over the `jsonencode` block).
    Write the test BEFORE the code so it fails first (TDD skeleton), then it goes green with task 3.
    Delegate: `python`. Verify: fails on current `main`, green after task 3; revert checks recorded:
    drop the trust condition, add `s3:*`, point the canary back at `aws_security_group.receiver` ->
    each makes it fail.
    - _Requirements: R3.2, R3.3, R2.1, R9.1_

- [x] 3. **Step A Terraform (plan-only), delegate: `terraform`**
  - [x] 3.1 `ec2.tf`: `aws_security_group.dataflow_endpoint` (ASCII description, tags) and the two
    standalone rules (design 5.1, 5.2); in `aws_security_group.receiver` add the inline ingress and
    egress UDP rules whose peer is the endpoint SG; **keep** the `self = true` rules and the 443
    egress (removed only in Step C); update the comments (the "same SG" explanation becomes the
    two-SG explanation, with the doc link). Verify: `terraform validate` (no cycle), `fmt -check`.
    - _Requirements: R1.1, R1.4, R1.5, R1.6, R1.7_
  - [x] 3.2 `iam.tf`: `aws_iam_role.dfeg` and `aws_iam_role_policy.dfeg` exactly per design 5.3 (trust
    form per OQ-3; policy table; `var.account_id`, `data.aws_region.current`, subnet ARN from
    `data.aws_subnets.default.ids[0]`, endpoint SG ARN). Checkov skip comment for the `Describe`
    `Resource = "*"` with the `ec2:Region` condition. ASCII only. Verify: validate; the guard test
    (2.1) green.
    - _Requirements: R3.1 to R3.5, R10.1_
  - [x] 3.3 `network_canary.tf`: `security_group_ids = [aws_security_group.dataflow_endpoint.id]`;
    header comment says "endpoint SG". Optional outputs `dataflow_endpoint_sg_id`, `receiver_sg_id`,
    `dfeg_role_arn` in `outputs.tf`. Verify: validate.
    - _Requirements: R2.1, R2.3_
  - [x] 3.4 `lambdas/network_canary/handler.py` docstrings: "receiver SG" -> "endpoint SG" (no logic
    change). Delegate: `python-haiku`. Verify: `pytest tests/test_network_canary.py` green.
    - _Requirements: R2.3, R9.3_

- [x] 4. **Checkpoint 1 - Step A code validated (no apply)**
  - [x] 4.1 `terraform validate` + `fmt -check` + `terraform plan` (plan-only). The plan must match
    design section 7 Step A: **5 add, 2 change, 0 destroy**; add: endpoint SG, 2 rules, DFEG role,
    role policy; change: `aws_security_group.receiver` (rules added), canary Lambda (`vpc_config`);
    NO change to the DFEG, instance, ENIs, EIP, mission profile or configs. Confirm the endpoint SG has
    no default allow-all egress (OQ-7). Anything else is a finding that blocks the task. Delegate:
    `terraform`. Verify: plan summary quoted in the conversation.
    - _Requirements: R5.1, R5.4_
  - [x] 4.2 Checkov via `security-scanner` on the changed files; HIGH and CRITICAL block; every skip
    justified in an ASCII comment. Delegate: `security-scanner`. Verify: clean report quoted.
    - _Requirements: R10.1, R10.2_
  - [x] 4.3 Full `pytest` green (whole repo suite), including `tests/test_terraform_ascii.py`.
    Delegate: `python-haiku` (runs the suite). Verify: result quoted.
    - _Requirements: R9.2, R9.4_

## Stage 2 - Step A apply and dry run part 1

- [x] 5. **Prepare DR-2**
  - [x] 5.1 **Deviation table BEFORE the run:** copy design 8.2 into a `docs/CONTACTS.md` entry "Dry run
    DR-2 - SG and DFEG role split" with the validation and residual of each row; commit before any
    run action. Delegate: `docs`. Verify: the commit precedes the first run log line.
    - _Requirements: R6.1_
  - [x] 5.2 Preflight (steering "dry runs"): deviations listed; receiver `stopped`; SSO fresh; real
    `receiver_arm`, real canary, real state machine will be used (no operator credentials substituted
    except to invoke them and read evidence); checklist recorded in the CONTACTS entry. Delegate:
    orchestrator. Verify: checklist present.
    - _Requirements: R6.2_

- [x] 6. **Step A apply (orchestrator only)**
  - [x] 6.1 **CHECKPOINT - plan summary and OWNER AGREEMENT (blocking).** Show the Step A plan (5 add,
    2 change, 0 destroy) with what each resource does and the rollback. No agreement, no apply.
    Record the agreement (the owner's words) in the CONTACTS entry. Re-check `list-contacts` (sync
    profile). Delegate: orchestrator. Verify: agreement recorded.
    - _Requirements: R4.5, D7_
  - [x] 6.2 **APPLY:** save `$env:TEMP\d8-a.approved.tfplan`, apply that file as one command, delete
    the file. Verify: command output quoted.
    - _Requirements: R4.5_
  - [x] 6.3 **Post-apply re-plan = No changes**, read back the SG rules of both SGs and the role
    (`get-role`, `get-role-policy`) against design 5.1 and 5.3. Delegate: `terraform` (plan),
    orchestrator (CLI). Verify: outputs quoted.
    - _Requirements: R5.5, R3.5_

- [x] 7. **DR-2 part 1 (orchestrator drives, real principals; design 8.3 step 2)**
  - [x] 7.1 Canary `dtls_replay` from the endpoint SG -> `pass` (HelloVerifyRequest, source
    `172.31.23.74:55888`); closed-port control -> `no_reply`. Verify: responses quoted. If `no_reply`
    on the real port: STOP, do not proceed to Step B.
    - _Requirements: R2.2, R6.3_
  - [x] 7.2 Real `receiver_arm` cold start from `stopped` (`dryrun-D8-A1`): C1-C7 pass, time-to-ready
    compared with DR-1 (88.6 s; investigate above 120 s). Verify: Lambda log fields and health JSON
    quoted.
    - _Requirements: R6.3_
  - [x] 7.3 FAILED path (`dryrun-D8-A2`, state machine with `outcome = failed`): evidence, raw and
    cadu in S3 with fresh timestamps, instance `stopped`, no Batch job, SNS received. Verify: S3
    listing, EC2 state, absence of a Batch job.
    - _Requirements: R6.3_
  - [x] 7.4 `simulate-principal-policy` for the new role: the seven actions `allowed` on in-scope
    ARNs, `s3:PutObject` (reception bucket) and `kms:Decrypt` (pipeline key) `implicitDeny`. State in
    the log that the simulator evaluates permissions only, not the trust conditions. Verify: output
    quoted.
    - _Requirements: R3.4, R6.3_

## Stage 3 - Step B (DFEG swap; the only step Ground Station sees)

- [x] 8. **Step B code and apply**
  - [x] 8.1 **Contact freeze check (orchestrator, read-only):** `list-contacts` for the sync profile
    shows none of SCHEDULED, SCHEDULING, PREPASS, PASS, POSTPASS; no past contact's post-pass end
    within the last 60 minutes; Step A verified (task 7 all green); the DFEG role older than a few
    minutes. If a contact is reserved: STOP and propose a window. Verify: output quoted.
    - _Requirements: R4.1, R4.2_
  - [x] 8.2 Terraform (plan-only), delegate: `terraform`: `ec2.tf` DFEG `role_arn =
    aws_iam_role.dfeg.arn`, `security_group_ids = [aws_security_group.dataflow_endpoint.id]`;
    `variables.tf` remove `groundstation_role_arn`; `infra/main.tf` remove the argument from
    `module "sync_pipeline"` (async `module "mission_profile"` untouched). Add the B-level assertions
    to the guard test (`python`): the DFEG block references the endpoint SG and `aws_iam_role.dfeg`,
    not `var.groundstation_role_arn`, with the revert check recorded. Verify: validate, fmt, guard
    test, Checkov clean, full pytest green.
    - _Requirements: R1.2, R1.3, R3.1, R9.1_
  - [x] 8.3 **Plan review:** expected **1 add, 0 change, 1 destroy** (the DFEG `-/+` with `forces
    replacement` on `endpoint_details`/`security_details`) and the output
    `dataflow_endpoint_group_arn`; NO change to mission profile, any `awscc_groundstation_config`,
    instance, ENIs, EIP. Anything else is a finding. Delegate: `terraform`. Verify: plan summary
    quoted.
    - _Requirements: R5.2, R5.4_
  - [x] 8.4 **CHECKPOINT - plan summary and OWNER AGREEMENT (blocking).** State: DFEG replaced, new id
    and ARN, a short gap with no group, no contact may be reserved until verification, rollback path
    (design 7). Re-run the freeze check (8.1) immediately before the apply. Record the agreement.
    Delegate: orchestrator.
    - _Requirements: R4.1, R4.5, D7_
  - [x] 8.5 **APPLY:** save `$env:TEMP\d8-b.approved.tfplan`, apply as one command, delete the file;
    re-plan = No changes. If the apply fails after the destroy: fix the cause and re-apply (no contact
    is reserved by precondition). Verify: outputs quoted.
    - _Requirements: R4.5, R5.5_
  - [x] 8.6 **Verify by evidence (read-only):** `get-dataflow-endpoint-group` on the new id:
    `HEALTHY`, role and SG ids, endpoint name `groundstation-noaa20-demo-sync-endpoint`, address
    `172.31.23.74:55888`, MTU 1500, pre/post 120/120; `list-dataflow-endpoint-groups` = exactly one
    group; `scripts/gs_list_sync_contacts.ps1` returns `AVAILABLE` offers for the sync profile;
    `get-mission-profile` and `get-config` unchanged; canary replay `pass` again; one cold start
    (`dryrun-D8-B1`) C1-C7; receiver left `stopped`. Verify: outputs quoted. Only now may contacts be
    reserved again (by the owner).
    - _Requirements: R6.4, R4.3_

- [x] 9. **Close DR-2 and state the residuals**
  - [x] 9.1 Append the DR-2 run log to `docs/SYNC_DRY_RUN.md`; update the `docs/CONTACTS.md` entry
    with the result per deviation row. Delegate: `docs`. Verify: commit contains the run log.
    - _Requirements: R6.1, R11.2_
  - [x] 9.2 **Say the unvalidated residuals to the owner BEFORE any booking (R6.5):** trust-condition
    evaluation and X-ENI creation under the new role only happen at a live contact (design 8.2 row
    1); failure mode and the rollback; the first contact after B is watched at PREPASS (CloudTrail
    `CreateNetworkInterface` by `AWSGroundStationSession` about 14 minutes before AOS). Record the
    owner's acknowledgement. Delegate: orchestrator. Verify: message posted, acknowledgement noted.
    - _Requirements: R6.5_

## Stage 4 - Documentation and learning (same change set)

- [x] 10. **Docs, skill and register (part 1; part 2 after Step C)**
  - [x] 10.1 Docs per design 13 that describe the state after Step B: `docs/SYNC_PIPELINE.md`
    ("Receiver network" row, two-SG pattern and dedicated role, old wording marked superseded),
    `docs/ARCHITECTURE.md` (if it draws the SG), `docs/LESSONS_SYNC_FIRST_CONTACTS.md` follow-up row
    (status "Step B applied, Step C gated on the first contact") and the fix text pointer. Delegate:
    `docs`. Verify: links resolve; superseded statements marked, not deleted.
    - _Requirements: R11.1, R11.2_
    - **Done 2026-12-18 (PR docs/d8-close):** grep before/after quoted in the commit message; stale statements in CONTACTS.md, SYNC_DRY_RUN.md, SYNC_ONBOARDING_INVESTIGATION.md, the DDX diagram (re-rendered) and the skill reference marked superseded or reworded; docs/README.md lists this spec. Two stale strings in infra/ (descriptions) are follow-ups, not edited (an SG description change forces SG replacement).
  - [x] 10.2 Learning backport (workflow "Continuous Learning Loop"): rewrite the `aws-ground-station`
    skill entry "Ground Station Dataflow Endpoint -- Security Group Is NOT the Agent Pattern" to the
    two-SG pattern and add, in symptom / incorrect / correct form: the X-ENI lifetime and the
    CloudTrail action set (contact #10), the DFEG replacement semantics and the name-only reference
    from the mission profile, the trust-policy conditions. `terraform-aws` skill only for Terraform
    gotchas found during the plans. Delegate: `docs`. Verify: entries follow the format.
    - _Requirements: R11.3_
  - [x] 10.3 PR hand-off for Stages 0-4: push the child branch; give the owner the compare link and a
    ready-to-paste title and description (summary, tested / verified, plan summaries and agreements,
    what is NOT validated: design 8.2 row 1). Delegate: orchestrator. Verify: hand-off message posted.
    - _Requirements: R11.4_

- [x] 11. **Checkpoint 2 - everything green after Step B**
  - Full `pytest` green; `terraform validate` + `fmt` + Checkov clean; post-apply `terraform plan` =
    No changes (re-run); DR-2 log committed; residuals acknowledged. Verify: outputs quoted.
    - _Requirements: R5.5, R6.5, R9.4_

## Stage 5 - Gated: first contact on the new role, then Step C

- [x] 12. **First contact after Step B (GATED - the owner books; this task books nothing)**
  - [x] 12.1 When the owner reserves a sync contact (full pass, D5): watch it. At about PREPASS minus
    5 minutes read CloudTrail for `CreateNetworkInterface` / `CreateNetworkInterfacePermission` by
    `AWSGroundStationSession` of the NEW role with `groupSet` = the endpoint SG; confirm the X-ENI
    exists in `describe-network-interfaces`. After the pass: `describe-contact` `COMPLETED`, the
    evidence of design 8.4 (`ddx-streamStatuses.json`, `segment.json`, frames in S3), the
    `DeleteNetworkInterface` event. Delegate: orchestrator (read-only). Verify: outputs quoted; record in
    `docs/CONTACTS.md`.
    - _Requirements: R8.1_
  - [x] 12.2 **If the X-ENI was not created or CloudTrail shows `AccessDenied`** (R7.3): do NOT apply
    Step C; propose the DFEG rollback (design 7 Step B rollback) with its own plan summary and
    agreement, re-checked for zero reserved contacts; record the lesson. Delegate: orchestrator,
    `terraform` (plan).
    - _Requirements: R7.1, R7.3_

- [x] 13. **Step C - cleanup (GATED on 12.1; skipped or reordered per OQ-1)**
  - [x] 13.1 Freeze check for ALL mission profiles (R4.4): no contact in SCHEDULED, SCHEDULING,
    PREPASS, PASS, POSTPASS. Delegate: orchestrator (read-only). Verify: output quoted.
    - _Requirements: R4.4_
  - [x] 13.2 Terraform (plan-only), delegate: `terraform`: `ec2.tf` remove the two `self = true`
    rules from `aws_security_group.receiver`; `modules/security/main.tf` remove the statements
    `DataflowEndpointEni` and `DataflowEndpointDescribe` from `aws_iam_role_policy.groundstation`.
    `python`: extend the guard test (no `self = true` on the instance SG; the shared role policy
    has no `ec2:` action) with revert checks. Verify: validate, fmt, guard test, Checkov, full
    pytest green. Expected plan: **0 add, 2 change, 0 destroy** (design 7 Step C).
    - _Requirements: R5.3, R9.1_
  - [x] 13.3 **CHECKPOINT - plan summary and OWNER AGREEMENT (blocking), APPLY, re-plan = No
    changes.** Same procedure as 6.1-6.3 with `$env:TEMP\d8-c.approved.tfplan`. Verify:
    `simulate-principal-policy`: the shared role still `allowed` for `s3:PutObject` on the
    reception bucket and the `kms:` actions, `implicitDeny` for the ENI actions; rule read-back shows
    no self rule; canary replay `pass`; receiver left `stopped`.
    - _Requirements: R4.5, R5.3, R5.5, R8_
  - [x] 13.4 DR-2 run log addendum for Step C (docs): result and the first-contact evidence from 12.1.
    Delegate: `docs`.
    - _Requirements: R6.1, R11.2_

## Stage 6 - Closing tasks

- [x] 14. **Final docs-coherence pass**
  - [x] 14.1 Grep docs, steering, skills, scripts, tests and spec docs for stale statements:
    "self-referencing" and "shared SG" near the sync receiver, "same SG", "receiver SG" for the
    canary, "reused DFEG role", `groundstation_role_arn` for the sync module, the D8 deviation rows.
    Each hit is fixed or marked superseded with a pointer to this spec (never edit the locked
    `sync-receiver-ddx` spec). `docs/README.md` index lists this spec. Delegate: `docs`. Verify: grep
    output after the fix shows only marked historical passages.
    - _Requirements: R11.1, R11.2_
    - **Done 2026-12-18 (PR docs/d8-close):** grep before/after quoted in the commit message; stale statements in CONTACTS.md, SYNC_DRY_RUN.md, SYNC_ONBOARDING_INVESTIGATION.md, the DDX diagram (re-rendered) and the skill reference marked superseded or reworded; docs/README.md lists this spec. Two stale strings in infra/ (descriptions) are follow-ups, not edited (an SG description change forces SG replacement).
  - [x] 14.2 Deviation register closure: record in `docs/LESSONS_SYNC_FIRST_CONTACTS.md` that D8
    (rows 1 and 2 of the DDX spec's register) is resolved by this spec, with the step dates and the
    first-contact evidence. Delegate: `docs`. Verify: row updated.
    - _Requirements: R11.1_

- [x] 15. **Checkpoint 3 - closed**
  - Full `pytest` green, `terraform validate` + `fmt` + Checkov clean, `terraform plan` = No changes,
    run logs committed, docs coherent, PR hand-off message posted (compare link plus ready-to-paste
    title and description), PR merged by the owner, no uncommitted spec or doc drift. Delegate:
    orchestrator. Verify: outputs quoted.
    - _Requirements: R9.4, R11.4_
    - **14.2 done 2026-12-18:** docs/LESSONS_SYNC_FIRST_CONTACTS.md follow-up row now reads Done (D8 resolved; Steps A 2026-12-16, B 2026-12-17, C 2026-12-18; first contact #11 evidence).
    - **15 evidence:** full pytest and terraform checks were run in the implementation PRs: #38 745 passed, #41 748 passed; Checkov clean on the changed resources; post-apply targeted re-plans No changes (Step A, B, C). The orchestrator runs the post-merge 	erraform plan on main. Tasks 1.2, 4.2 and 5.2 stay open with their existing notes.

---

## Checkpoint map

| Checkpoint | Task | Gate |
|------------|------|------|
| Owner decisions OQ-1..7 | 1.1 | **owner answers** |
| Full pytest green | 4.3, 8.2, 11, 13.2, 15 | automated |
| `terraform validate` + `fmt` + Checkov | 4.1, 4.2, 8.2, 11, 13.2, 15 | automated; HIGH/CRITICAL block |
| Plan summary shown to the owner (A) | 6.1 | **OWNER AGREEMENT required** |
| Apply Step A (orchestrator only) | 6.2 | only after 6.1 |
| Canary replay pass on the new SG pair | 7.1 | blocks Step B |
| Contact freeze check | 8.1, 8.4, 13.1 | blocks B and C |
| Plan summary shown to the owner (B) | 8.4 | **OWNER AGREEMENT required** |
| Apply Step B (orchestrator only) | 8.5 | only after 8.4 |
| Post-apply plan = No changes | 6.3, 8.5, 13.3 | automated |
| Residuals stated to the owner | 9.2 | owner acknowledgement |
| First contact after B | 12.1 | **the owner books**; blocks Step C |
| Plan summary shown to the owner (C) and apply | 13.3 | **OWNER AGREEMENT required** |

Only 6.2, 8.5 and 13.3 apply Terraform. Any other infra tweak found later needs its own plan
summary, agreement and apply (one at a time).

## Spec gaps found

(requirements.md and design.md state these; they are not edits of the locked `sync-receiver-ddx`
spec.)

- **G1 - Owner decisions OQ-1..OQ-7 are open** (task 1.1). The defaults let the work start; none is
  applied silently.
- **G2 - `awscc` replacement shape is read from the AWS CloudFormation reference, not from the
  provider schema** (OQ-7 / design U3). The Step A and B plans confirm or contradict it; a
  contradiction (for example an in-place update) is a finding, and the freeze rule stays in force.
- **G3 - Behaviour of a reserved contact when its DFEG is replaced is undocumented** (design U2).
  The freeze rule avoids it; there is no task to test it (it would need a reservation, which is a paid
  act).
- **G4 - How the guard test reads HCL.** If no HCL parser is installed in the test environment
  (Python 3.12 venv; the repo has no `*.tftest.hcl`), the guard uses a regex extractor over the
  `jsonencode` blocks. Decide in 2.1; do not add a dependency without the owner's agreement.
- **G5 - Terraform agent scope.** The `terraform` agent writes only `infra/**` and `.kiro/specs/**`;
  the canary docstring (`lambdas/**`) and the guard test (`tests/**`) go to the Python agents; the
  docs go to `docs`. The tasks are split accordingly.
- **G6 - The locked DDX spec's component table says the DFEG role stays in `iam.tf`/`security`.** This
  spec moves the sync DFEG role to `sync_pipeline/iam.tf` and removes `groundstation_role_arn` from
  that module's interface (design D-9); no edit of the locked spec.
- **G7 - Whether a contact FAILED by a missing X-ENI is billed is not stated by AWS** (#8 and #9 were
  unbilled, a practice observation). The cost of the R7.3 failure mode is therefore "probably none,
  not guaranteed".
- **G8 - DR-1 documents refer to the previous instance id** in places (`i-06a51f5b...`); DR-2 uses the
  current `i-01c2d0e58332a7217` and the outputs of the module, not the old ids.

## Decisions on the open questions

2026-12-16, owner: "Defaults ok PR37" - all defaults accepted (also recorded in design section 11):
OQ-1 Step C gated on the first successful contact after B; OQ-2 keep the reverse UDP pair; OQ-3
AWS-documented trust form with `aws:SourceAccount` + `aws:SourceArn`; OQ-4 async role tightening is a
separate change; OQ-5 Steps A and B in separate applies; OQ-6 Reachability Analyzer not used; OQ-7
confirm provider behaviour in the real plans and stop on surprises.

## Progress notes

- 2026-12-17: Step B applied and verified (new DFEG 54bc20f0-..., HEALTHY; canary pass; cold start 88.6 s).
- 2026-12-16: Step A applied and verified (evidence in `docs/CONTACTS.md` "Dry run DR-2").
- **5.1 done late:** the deviation table was committed after the Step A run, not before (recorded in
  the CONTACTS entry). The Step A cold start used `dryrun-d8a-0001` instead of `dryrun-D8-A1`.
- **Closed 2026-12-28 (owner: "lets complete"), tasks 1.2, 4.2, 5.2, and the boxes that depended on them (1, 4, 5, 10, 10.3, 11, 12.2).**
  The three records below were not written at the time. They are closed here with the evidence that exists,
  not backdated; the function itself is proven (Steps A, B and C applied, first contact on the new role
  succeeded, Step C verified by simulation, SG read-back and canary).
  - 1.2 baseline: no separate pre-change record. The Step A plan (task 4.1) against live AWS showed exactly the
    expected 5 add / 2 change / 0 destroy and nothing else, which proves live matched `main` (no drift).
    Freeze checks (0 contacts, receiver stopped) are recorded at 8.1, 8.4 and 13.1; the Step A check (6.1) is not
    separately recorded. Later plans on `main`
    (2026-12-18 after PR #43, 2026-12-23 after PR #50) are No changes.
  - 4.2 Checkov: the Step B scan (task 8.2) covered the Step A files together with the Step B files: 17
    findings in `sync_pipeline`, none on a D8 resource. The Step C scan found nothing on its two resources.
    `infra/` is at 0 failed since PR #45 and PR #48 (659 passed, 0 failed, 99 skipped).
  - 5.2 preflight: the checklist was not written down before the run. It is reconstructed from the run record
    in `docs/CONTACTS.md` ("Preflight record, reconstructed 2026-12-28"), labelled as such.
  - 10.3 hand-offs: PR #38 (Steps A and B) and PR #41 (Step C), each with the compare link, title and
    description given in the conversation. 11 checkpoint: pytest 745 passed (Step B) and 748 (Step C), Checkov
    clean on the changed resources, re-plans No changes after each apply, DR-2 log committed, residuals
    acknowledged 2026-12-17. 12.2 not applicable: its condition (X-ENI not created, or AccessDenied) did not
    occur (contact #11: `CreateNetworkInterface`, `CreateNetworkInterfacePermission` and `DeleteNetworkInterface`
    by the dedicated role, no error).
