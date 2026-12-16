# Requirements: Python 3.14 Runtime Upgrade (Lambdas, VIIRS render image, test interpreter)

## Introduction

`docs/LESSONS_SYNC_FIRST_CONTACTS.md` carries an open follow-up row (decided by the owner on
2026-12-11, "separate change after the sync-receiver-ddx cutover and first DDX contact"):

> Python runtime upgrade: all 6 Lambdas (`python3.12`, deprecated Oct 31, 2028) and the VIIRS render
> image (`python:3.12-slim`) to 3.14 (deprecation Jun 30, 2029), with `test_env` rebuilt to match.
> The receiver's on-instance scripts stay on the DDX AMI system Python 3.9.

The steering lesson "Python Test Environment -- Keep the Venv on the Production Lambda Runtime"
(`.kiro/steering/aws-knowledge.md`) says the test interpreter must match the deployed runtime and that
a runtime upgrade is one separate change. The trigger is met: contact #10 (2026-12-13) was the first
successful DDX contact, the receiver cutover is applied, and no contact is scheduled
(read-only `list-contacts`, 2026-12-16).

This spec moves every Python runtime that this repository owns and can move to 3.14, keeps the two it
cannot move on a recorded floor (3.9 receiver, 3.10 SDR image), and defines how the change is
validated without CI and without risking a booked contact. Facts read on 2026-12-16 (read-only AWS,
PyPI resolver, AWS and Python documentation) are in design section 2 with their sources.

Companion documents: [`design.md`](design.md), [`tasks.md`](tasks.md). Sibling spec that touches the
same Terraform module and must be sequenced with this one:
[`d8-sg-role-split`](../d8-sg-role-split/requirements.md).

### Decisions already taken (not open)

| Id | Decision | Source |
|----|----------|--------|
| D1 | Target is Python **3.14** for the 6 Lambdas, the VIIRS render image and the test interpreter | owner, 2026-12-11 (row above) |
| D2 | The receiver's on-instance scripts stay on the DDX AMI system Python 3.9 | owner, 2026-12-11 |
| D3 | Runtime upgrades are one separate change, not mixed with feature work | steering `aws-knowledge.md` |
| D4 | Terraform: subagents plan only; the orchestrator applies after explicit owner agreement on a plan summary; one apply at a time | repo rule (`delegation-and-safety.md`) |
| D5 | Verify by evidence (products, `ProductsWritten` after upload), never by exit code | repo rule |
| D6 | Dry runs exercise the real live path with real principals; deviations listed before the run | repo rule (2026-11-23) |

## Glossary

- **Runtime**: the interpreter a component executes on: a Lambda `runtime` string, a container base
  image, or the venv used for tests.
- **Floor**: the oldest interpreter a script must still run on because the component that executes it
  cannot move (3.9 on the receiver, 3.10 in the SDR image).
- **Replay**: re-running the render Batch job on the stored inputs of an existing contact, writing
  to a different `CONTACT_ID` so no live product is touched (design 5.6).
- **Last-good image**: the ECR digest of the render image that is `latest` before this change.
- **Freeze**: no contact in `SCHEDULED`, `SCHEDULING`, `PREPASS`, `PASS`, `POSTPASS` and no running
  pipeline execution, checked read-only immediately before an apply or an image push.

## R1 - Inventory and scope are explicit

**User story:** as the owner, I want every Python runtime in the repository classified in or out of
scope with a reason, so that nothing is upgraded by accident or forgotten.

1. The design lists every Lambda (name, module, runtime, memory, timeout, dependencies, layers,
   trigger, live or not), the render image, the SDR image, the CodeBuild images, the receiver's
   on-instance scripts, the operator-box interpreters and the test venv.
2. Each entry is marked IN SCOPE (moves to 3.14), FLOOR (stays; guarded) or OUT (not touched), with
   the reason. The receiver's scripts are explicitly FLOOR 3.9 and the reason is stated (D2).
3. Components that exist in the repo but not in the account (the `data_processor` Lambda, module
   disabled by `enable_processing_pipeline = false`) are listed as IN SCOPE for the source change and
   marked "no live resource".

## R2 - Lambdas run on `python3.14`

1. Every `aws_lambda_function` in `infra/` declares `runtime = "python3.14"`: contact_scheduler,
   data_processor, viirs_orchestrator, aggregation_trigger, receiver_arm, network_canary.
2. Architecture (`x86_64`), memory, timeout, handler names, environment, IAM, layers (none) and
   triggers are unchanged. No function is replaced: the Terraform plan shows in-place updates only.
3. Each handler (except 
etwork_canary, which has no boto3 and logs the interpreter version only) logs one structured line at cold start with the interpreter, `boto3` and `botocore`
   versions (`runtime_info`), so the runtime is provable from CloudWatch without a code read. The
   line contains no secret and no identifier.
4. No handler gains a third-party dependency. The handlers keep using the runtime-provided `boto3`
   (as today); the version that the 3.14 runtime provides is recorded (design 5.3).
5. The `contact_scheduler` Lambda is never invoked for validation: it calls `ReserveContact`, which
   books a paid contact. Its validation is unit tests plus the configuration read-back.

## R3 - The VIIRS render image runs on Python 3.14 with pinned, wheel-only dependencies

1. `docker/viirs-visualization/Dockerfile` is based on `python:3.14-slim-trixie` (floating patch, fixed
   Debian release) and installs its Python dependencies from a committed file of exact pins
   (`==`), with `--only-binary=:all:` so a missing wheel fails the build instead of compiling.
2. The pin set resolves to `cp314` `manylinux` x86_64 wheels for every compiled package (verified
   2026-12-16, design 2.3). The previous pins (numpy 1.26.4, scipy 1.13.0, matplotlib 3.9.0,
   cartopy 0.23.0, h5py 3.11.0, rasterio 1.3.10, Pillow 10.3.0, cbor2 5.6.0, boto3 1.34.0) have no
   `cp314` wheel and are replaced.
3. The image build runs a smoke script that fails the build unless: the interpreter is >= 3.14.5
   (3.14.0-3.14.4 shipped the incremental GC that upstream reverted), every render dependency
   imports, `pip check` is clean, and a minimal Agg figure, a PROJ transform, a GDAL CRS lookup and
   an HDF5 write succeed.
4. Every third-party module imported under `scripts/viirs/**` is covered by the pin file (a test).
5. The Natural Earth pre-download steps and the apt packages are unchanged by this spec.

## R4 - The test interpreter matches the deployed runtime, and a test enforces it

1. A new `test_env` on Python 3.14.x is built from a committed, pinned requirements file
   (`tests/requirements.txt`) with wheels only. Today there is no such file: `test_env` is
   unreproducible.
2. The full suite passes on it with the same result as the 3.12 baseline (737 passed, 3 skipped on
   2026-12-16, identical on both interpreters).
3. A guard test fails when the running interpreter's `major.minor` differs from the `runtime` declared
   in `infra/**/*.tf`, or the render image base tag differs, with a message naming the lesson. It
   passes at every stage of the migration when the matching venv is used.
4. The 3.12 venv is kept until the cutover criteria in design 9 are met, then rebuilt on 3.14 under
   the name `test_env` (a Windows venv is not relocatable).

## R5 - Components that stay behind keep a guarded floor

1. Scripts executed on the receiver (`sync_receiver_listen.py`, `sync_receiver_inject.py` and the
   Python heredocs of the receiver shell scripts) keep passing `ast.parse(..., feature_version=(3, 9))`
   and keep `from __future__ import annotations`.
2. Scripts executed in the SDR image (system Python of Ubuntu 22.04) keep passing
   `feature_version=(3, 10)`. The list of those scripts is derived from the Batch commands and the
   buildspecs and lives in the guard test.
3. A test states why the 3.9 PEP 604 crash can no longer be detected by running the code on 3.14
   (deferred annotations) and that the AST guard is the control.

## R6 - Staged apply, predictable plan shapes

1. No Terraform change is needed for the render image. Terraform changes are limited to the six
   `runtime` strings and comments, in two applies: **Apply B** (contact_scheduler, aggregation_trigger,
   viirs_orchestrator; data_processor in a disabled module) and **Apply C** (receiver_arm,
   network_canary, in `sync_pipeline`).
2. Expected plan shape per apply (design 6): B = 0 add, 3 change, 0 destroy; C = 0 add, 2 change,
   0 destroy; no `forces replacement`. Anything else stops the apply.
3. Subagents run `terraform validate`, `fmt` and `plan` only. The orchestrator applies only after the
   owner agreed, in the conversation, to a plan summary; one apply at a time across sessions; the plan
   file is deleted right after.
4. `terraform validate` does NOT validate the `runtime` value with the locked provider (aws 5.100.0
   accepted `python3.99`, design 2.2); the guard test and the botocore enum check replace that gate.

## R7 - Validation by evidence, without CI

1. Lambdas: for each function, `get-function-configuration` shows `python3.14`, and a CloudWatch line
   `runtime_info` with `python=3.14.x` is read after a safe invocation or a real run. Invocation
   exit status alone is not evidence.
2. Render image: a **replay** of contact #10's stored inputs with the old image (R0) and the candidate
   (R1), each under its own `CONTACT_ID`, then a product comparison (R0 vs the existing production
   products, R1 vs R0). Evidence is the products under `products/<date>/<replay id>/`, the
   `ProductsWritten` metric emitted after the upload with a non-zero value, `render_entrypoint.sh
   complete` in the log, and fresh object timestamps.
3. Product comparison is a committed script with tests (`scripts/compare_render_products.py`). Its
   thresholds are calibrated on the R0 vs production comparison before R1 is judged (design 5.5).
4. `receiver_arm` and the canary: a dry run on the real path with real principals and the instance
   `stopped` at start (the DR-1 / DR-2 procedure), deviations listed before the run (D6).
5. `viirs_orchestrator`: an end-to-end replay through the orchestrator on a copied replay prefix, or
   a documented acceptance of next-contact evidence (open question OQ-6).

## R8 - Live-contact constraints

1. Every apply, ECR tag change and image push is preceded by a freeze check (read-only) and refused
   when it fails. The owner books nothing between the image build and the decision to keep or roll back.
2. `receiver_arm` and the canary are changed only when the sync path is idle and, if the D8 spec is
   in progress, only at a point where its dry-run result is not pending (design 6.2, OQ-2).
3. This spec books, reserves or cancels no contact and never invokes `contact_scheduler`.
4. The first real contact after Apply C and after the image build is a gated observation task with
   its own evidence list; this spec books nothing.

## R9 - Rollback is documented and rehearsed on paper

1. Lambda rollback: revert the `runtime` strings (and the `runtime_info` line if it caused the fault),
   plan, agree, apply. In place, no data migration, no versioned alias involved (none exist).
2. Image rollback: retag the last-good digest as `latest` (ECR `put-image`), no rebuild, no Terraform.
3. The last-good digest is recorded and tagged `py312-last-good` BEFORE the candidate build, and the
   ECR lifecycle policy (keep the last 5 images, any tag) is accounted for: at most 3 pushes happen
   before the keep-or-roll-back decision (design 5.4).
4. `python3.12` stays supported by Lambda until 2028-10-31, so a rollback is never time-pressured.

## R10 - Tests, guards and security

1. The suite is green on the 3.14 venv after every task that changes code; new tests fail when the
   code they cover is reverted (revert checks recorded).
2. `tests/test_terraform_ascii.py` stays green (ASCII argument values only).
3. Checkov (via `security-scanner`) is run on the changed Terraform; HIGH and CRITICAL findings
   block; no new `checkov:skip` without a justification.
4. Dependencies are exact-pinned, wheel-only, from PyPI; no package is added that is not already a
   direct or transitive dependency of the current stack, except those the resolver adds (design
   2.3). No secret enters the image, the requirements file or a log.
5. Python 3.14 does not change the IAM, network or encryption posture of any resource.

## R11 - Documentation and learning

1. Docs and steering that state "3.12" as the runtime or as the test interpreter are updated or
   marked superseded (list in design 13). The locked `sync-receiver-ddx` spec is not edited.
2. The follow-up row in `docs/LESSONS_SYNC_FIRST_CONTACTS.md` is closed with the evidence, and new
   follow-ups found here (SDR image on Python 3.10; unpinned SDR pip installs; `aggregation_trigger`
   unused for 60 days) are recorded as rows.
3. The learnings of design 13 are backported into the steering and skill files (continuous learning
   loop), each in symptom / incorrect / correct / why form.
4. The closing tasks follow the repo convention (docs-coherence pass, closing checkpoint with PR
   hand-off message).

## Assumptions

- A1. Runtime-included `boto3` on `python3.14` is recent enough for every API the handlers call. Not
  verifiable without creating a function; measured by `runtime_info` (design 5.3).
- A2. The render replay uses the input prefix of contact #10 in `groundstation-noaa20-sync-output-471112743408`
  (`contacts/2026/12/13/16b87802-bf7a-45b3-8624-e5fc7e69516d/sdr/`, 208 objects, 8.6 GiB, listed
  2026-12-16). It still exists when the task runs (re-checked in task 1.2).
- A3. The existing production products of that contact (rendered 2026-12-16 11:15 UTC by the image
  pushed 2026-12-16 11:09 +01:00, digest `sha256:144bb842...`) are an acceptable baseline for R0.
- A4. The owner pushes the implementation branch to GitHub: the viirs CodeBuild project builds from
  GitHub with `--source-version <branch>` and the agent cannot authenticate to GitHub.
- A5. No numeric change in the render output beyond library-version noise is acceptable without the
  owner's review of the comparison numbers.

## Out of scope

- The SDR pipeline image's Python (Ubuntu 22.04 system Python 3.10; moving it means a base-OS change
  with SatDump, RT-STPS and CSPP): recorded as a follow-up.
- The receiver's on-instance Python (AL2023 system Python 3.9, DDX AMI): recorded as accepted debt.
- Moving Lambdas to `arm64`, adding layers, vendoring dependencies, Powertools, SnapStart.
- Retiring the `aggregation_trigger` Lambda or the `processing/` legacy buildspecs (OQ-7).
- Removing the apt GDAL/GEOS/PROJ packages from the render image (they may be redundant with the wheels;
  not verified; OQ-11).
- Pinning the unpinned `pip3 install` lines of the SDR image and the legacy `processing/Dockerfile`.
- The AWS-managed `aws-controltower-NotificationForwarder` Lambda (python3.13).
- Python 3.15 (Lambda lists it; the owner decided 3.14; OQ-1).
- Changing ECR lifecycle policies or the CodeBuild projects.

## Open questions (decisions needed from the owner; design 11)

> **Owner decision 2026-12-16: all defaults accepted** (OQ-1 to OQ-13 as written below, each 'Default' or 'Proposed answer' column is the decision).

OQ-1 3.14 or 3.15. OQ-2 sequencing with D8. OQ-3 build the candidate straight to `latest` under a
freeze (design choice) or add a candidate tag and job definition. OQ-4 comparison thresholds.
OQ-5 owner agent for the Dockerfile. OQ-6 orchestrator end-to-end replay with an 8.6 GiB copy.
OQ-7 `aggregation_trigger`: upgrade or retire. OQ-8 branch push. OQ-9 SDR image follow-up spec.
OQ-10 ECR lifecycle exemption for the rollback anchor. OQ-11 apt libraries. OQ-12 `test_env`
cutover date and deletion of the 3.12 venv. OQ-13 confirm that Ubuntu 22.04's Python in the SDR image is 3.10 (unverified).
