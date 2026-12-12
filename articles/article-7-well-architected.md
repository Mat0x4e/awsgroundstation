# Working Is Not Well-Architected: Bringing a Rented Ground Station into Line with the Framework

The first version of this ground station received NOAA-20 and produced calibrated imagery. It also ran batch compute on a build service, depended on hand-installed software on two servers, and reported success on runs that had produced nothing. This article records how the project was reviewed against the six pillars of the AWS Well-Architected Framework, what changed under each, which deviations were accepted on purpose, and the rules that governed every change.

| Review findings (pillar tables) | Compute per contact | Antenna per contact | Recorded deviations (sync receiver) | Non-ASCII debt |
|---|---|---|---|---|
| 18 | ~$1-2 on Batch Spot | ~$110-130 | 10 | 28 values, 13 files |

[Part 1](./article-1-cloud-opensource.md) and [Part 2](./article-2-nasa-software.md) cover how a pass becomes imagery. [Part 5](./article-5-mission-planning.md) covers how the pass is chosen. This part covers the architecture underneath. [Part 8](./article-8-synchronous-reception.md) describes the synchronous path and [Part 9](./article-9-testing-lessons.md) the testing procedure and lessons.

## Starting state

The review compared the deployed Terraform and handler code with the framework, not with intentions. Two themes dominated the findings.

- **Drift from infrastructure as code.** The image-build CodeBuild project existed in no Terraform, and a permission had been added to its role by hand. Both EC2 instances carried a hand-installed RT-STPS and CSPP under `/opt`, protected only by an `ignore_changes` rule.
- **Success inferred, not observed.** A `SUCCEEDED` Step Functions execution proved neither good chunks nor imagery, and the async pipeline emitted no failure signal.

## The six pillars

The review produced 18 findings across five pillar tables: operational excellence 3, security 4, reliability 7, performance 2, cost 2. The sixth pillar, sustainability, was assessed in the sync receiver design.

| Pillar | Change | Number |
|---|---|---|
| Operational excellence | Image-build project moved into Terraform; `/opt` drift detected by an SSM association (`OptDriftDetected`); receiver rebuilt from Terraform and an idempotent script | 3 findings |
| Security | Metric permission conditioned on namespace; `logs:*` narrowed to three write actions; IMDSv2 required on the receiver; SSE-KMS throughout | 4 findings |
| Reliability | Alarms on failed executions, failed chunks, failed visualization, zero products and receiver readiness; `ProductsWritten` emitted after upload; endpoint pinned to a fixed network interface | 7 findings |
| Performance efficiency | CSPP lookup tables cached in S3; fan-out moved to Batch on EC2 Spot; receiver sized to the DDX floor of 4 vCPUs (`c6i.xlarge`) | ~10 min saved per contact |
| Cost optimization | Receiver stopped between contacts; no NAT gateway; account budget with alerts at 80%, 100% and forecast; scheduler disabled | ~$1-2 compute vs ~$110-130 antenna |
| Sustainability | Stopped-between-contacts compute, on-demand Batch for aggregation | no always-on component beyond one Elastic IP |

Two measurements shaped the compute decision. The CodeBuild fan-out consumed about 490 build-minutes per contact, estimated at ~$7-9, and in one rehearsal most of a 57-minute run was queue time against the account's concurrent-build limit. Moving to Batch on EC2 Spot removed that limit. The acceptance run (contact 7, 2026-10-17) processed 50 chunks with none failed on about 19 concurrent Spot instances. Compute is cheap on every option; the decision was about throughput and fitness for purpose, not money.

Reliability changes kept deliberate tolerances. The 100% chunk-failure tolerance remains, because partial passes are still useful; `ChunksSucceeded` and `ChunksFailed` make degradation visible instead. The visualization failure catch remains; `VisualizationFailed` and a notification make it observable.

## Converge early, mutualize the rest

Adding the sync (demod/decode) path raised a structural question: build a second pipeline or reuse the first. The principle adopted on 2026-11-20 is that the two paths converge at the first artifact they have in common and share everything after it. A path-specific component needs a reason in the data.

![Two downlinks converge on CCSDS frames in S3](./diagrams/out/article-7-converge-early.png)

**Fig 1** - Reception and demodulation differ by nature. From the frames in S3 onward, both paths use one aggregation job, one image, one set of CSPP assets and one visualization.

The remaining differences are parameters. The antenna output keeps pseudo-noise (PN) randomization and SatDump removes it, so the shared job runs with `PN_ENCODED=true` for sync and `false` for async. Each path also keeps its own output bucket, so that IAM scoping stays per pipeline; merging the buckets is the next candidate and is not done.

Consequences: the receiver only captures and uploads, so no hand-installed prerequisite remains on it; every sync capture is replayable from S3; a fix to the shared chain lands once.

## Deviation register and accepted debt

A finding does not always become a change. The sync receiver design records 10 deviations from AWS Ground Station guidance, each with a reason and a planned resolution. Three are tracked as temporary debt.

| Debt | Why accepted | Resolution trigger |
|---|---|---|
| One security group on the receiver, the Ground Station network interface and the canary; one IAM role used for async delivery and for endpoint creation | The configuration was proven live on contact #9; changing the dataflow endpoint probably replaces it and touches the mission profile (unverified), which would leave two suspects if the first paid DDX contact failed | Separate change after the first successful DDX contact: two security groups, dedicated endpoint role |
| 28 non-ASCII values in Terraform arguments in 13 files outside `sync_pipeline` | Such characters pass `terraform validate` but fail `apply` at resource creation; a guard blocks new ones and a known-debt test pins the count | Separate change after the cutover |
| Python runtime: six Lambdas on 3.12 and the render image on `python:3.12-slim`, with 3.14 as the target | 3.12 Lambda deprecation is 2028-10-31; the on-instance receiver scripts stay on the AMI's system Python 3.9 | Separate change after the cutover and the first DDX contact |

Other recorded tradeoffs are a single region without disaster recovery, a receiver in one Availability Zone and use of the default VPC. The register's rule is that a documented tradeoff passes review and an undocumented one is a finding.

## Change discipline

The controls matter as much as the architecture, because the change process is where a Well-Architected state is lost.

```mermaid
flowchart LR
  I["Subagent implements<br/>one task"] --> V["validate + plan<br/>(plan only)"]
  V --> S["Security gate<br/>HIGH/CRITICAL block"]
  S --> R["Review against<br/>evidence"]
  R --> P["Plan summary<br/>shown to the user"]
  P -->|explicit agreement| A["Orchestrator applies<br/>saved approved plan"]
  A --> E["Verify by evidence<br/>re-run plan"]
```

**Fig 2** - Subagents stop at the plan. The orchestrating session applies only a plan the user has agreed to, as one unchained command on a saved plan file, deletes the file afterwards, and runs one apply at a time. A hook blocks any other apply or destroy form.

Verification uses artifacts, not exit codes: products under the pass prefix, a non-zero `ProductsWritten` emitted after upload, fresh object timestamps. Dry runs use the real triggers and principals, with every deviation from live conditions listed beforehand and validated another way.

## What it was worth

The antenna dominates the cost of a contact at roughly $110-130, against roughly $1-2 of compute. Well-Architected work therefore does not reduce the bill materially. Its value is in the other direction: a contact that costs $110-130 must not be wasted by a silent failure, an unreplayable capture or an accidental booking. Two measures address exactly that. An alarm on zero products turns an invisible failure into a notification. A replayable capture in S3 turns a lost decode into a re-run. The budget guardrail exists because an enabled scheduler once reserved two unintended paid contacts.

The framework also has a cost in effort. Every change passes four gates and, for infrastructure, an explicit agreement before apply. That is slower than editing a file. In exchange the backlog of review findings closed without reopening, and the state of the account can be rebuilt from the repository. For a demonstrator with a single operator, some pillar items remain deliberately unmet, and the register states which.

## Lessons that generalise

- A review is credible only if each finding points to a confirmed line of code.
- Tolerances that are sound in isolation (partial-pass tolerance, caught render failures) need a signal, otherwise their combination hides failure.
- A decision that was never made, such as the choice of CodeBuild as batch engine, should be recorded as a decision once its original reason disappears.
- Debt is acceptable when it has a reason, an owner-visible tracker entry and a trigger.

## Status

The async path has flown end to end on Batch with alarms on its outcomes. The sync path has not delivered frames: contacts #8 and #9 failed, the receiver was rebuilt around the dataflow endpoint application and the cutover was applied on 2026-12-11. The dry run is pending, and the packet format remains unvalidated until a real contact.

## Sources in the repository

- `docs/ARCHITECTURE.md` (principle section, two-pipeline diagram, accepted tradeoffs)
- `docs/ARCHITECTURE_REFINEMENT.md` (pillar findings, ADR-002)
- `.kiro/specs/sync-receiver-ddx/design.md` (section 11: pillars, deviation register)
- `docs/LESSONS_SYNC_FIRST_CONTACTS.md` (follow-ups)
- `.kiro/steering/delegation-and-safety.md`
- `docs/OPERATOR_RUNBOOK.md`
- `tests/test_terraform_ascii.py`
- `articles/diagrams/article-7-converge-early.yaml`
