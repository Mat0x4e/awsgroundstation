# Implementation Plan: Python 3.14 Runtime Upgrade (Lambdas, VIIRS render image, test interpreter)

## Overview

Implements [`design.md`](design.md) for [`requirements.md`](requirements.md). Order is chosen for
safety and for a cheap rollback at every step: owner decisions and a read-only baseline first, then the
test environment and compatibility scan (nothing deployed), then code and Terraform as plan-only
commits, then the render image (build under a freeze, replay, compare, keep or roll back by retag, no
Terraform), then Apply B (three non-sync Lambdas), then Apply C (the two sync Lambdas, after the D8
ordering decision), then a gated observation of the first real contact, then docs, then the closing
tasks. **No task books, reserves or cancels a contact. No task invokes `contact_scheduler`.**

**Delegation (non-negotiable, `.kiro/steering/delegation-and-safety.md`):**
`*.tf` / `*.tfvars` / `*.tftest.hcl` -> `terraform` subagent (**PLAN-ONLY**: `terraform validate`, `fmt`,
`plan`; never `apply` / `destroy`). `*.py` -> `python` (new or multi-file), `python-haiku` (small
mechanical: run tests, execute a script, update a docstring or constant), `python-debugger` (cross-file
bug or after `python` failed). Bash scripts and `*.tftpl` -> `python` (decided 2026-11-27). The
Dockerfile, `requirements.txt` and the smoke script have no named owner: `python` is the nearest owner
(OQ-5; recorded in task 10.3). Docs and diagram YAML -> `docs` (docs-writer) or the orchestrator.
Checkov -> `security-scanner`. `orchestrator` = the main session. **Only the orchestrator applies and
runs AWS writes, only after the owner has explicitly agreed to a summary shown in the conversation**;
for Terraform: save `$env:TEMP\py314-<b|c>.approved.tfplan`, apply exactly that file as one unchained
command, delete the plan file right after (success or failure), never reuse it, one apply at a time
across all sessions. "Go ahead with the work" is not agreement to apply or to write to AWS.

**Apply tree and PR split (rule):** Apply B and Apply C run from the child branch; until its PR is merged live state is AHEAD of main (plan on main = No changes does not hold in that window; baseline is the plan on the branch HEAD; re-plan on main after the merge = No changes). The Batch C commit (4.2) goes in a second PR if D8 is not yet merged.

**Git hygiene:** implementation on a child branch of `specs/d8-sg-role-split-and-python-314`
(suggested `feat/python-314-upgrade`, OQ-8); one concern per commit; stage files by name; never commit to
`main`; the owner pushes the branch and opens/merges PRs (every hand-off gives the compare link and a
ready-to-paste title and description: summary, tested / verified, not included).

**Terraform providers:** shared plugin cache only; never edit it; never two `terraform init` at once
(main checkout and worktrees); 32-bit build limit on large plans. Non-ASCII argument values break apply
(`tests/test_terraform_ascii.py` guards it).

**Test rule:** every new test must fail if the code it covers is reverted. Where a sub-task says
"revert check", run the test against the old code (or with the fix removed) and record that it fails.

**Interpreters while migrating:** `test_env` = 3.12.10 (kept), `test_env314` = 3.14 (new). Say which one
each command uses; `./test_env314/Scripts/python.exe --version` before every suite run.

**Status of the contact book (2026-12-16):** nothing scheduled in the next 30 days. Task 1.2
re-checks it; every apply and image push re-checks it (freeze).

---

## Stage 0 - Decisions and baseline (nothing changed)

- [ ] 1. **Owner decisions and baseline**
  - [ ] 1.1 **CHECKPOINT - owner decisions OQ-1 to OQ-13** (design section 11). Present each with its
    recommendation and wait. Blocking ones: OQ-2 (order relative to D8), OQ-3 (candidate to `latest`
    under a freeze), OQ-5 (Dockerfile owner), OQ-6 (orchestrator copy replay), OQ-8 (branch name and who
    pushes). Record the answers in "Decisions on the open questions" below. Delegate: orchestrator.
    - _Requirements: R1, R6, R8_
  - [ ] 1.2 **Baseline (read-only):** (a) `terraform plan` on the base = No changes (`terraform`
    agent, plan-only); (b) `list-contacts` SCHEDULED/SCHEDULING = none; (c) `list-functions` runtimes,
    `get-function-configuration` of the five live functions, ECR `describe-images` of both repos (digest
    of `latest`; image count), `batch describe-job-definitions`; (d) the contact #10 input prefix still
    lists 208 objects / 8.6 GiB and the three composites exist under `products/2026/12/13/<id>/`
    (assumption A2/A3); (e) `pytest` on `test_env` (3.12) = 737 passed, 3 skipped (record the number);
    (f) SDR image Python: find the version from an existing Batch log of the chunk or aggregation job
    (`python3 --version` is not logged today: if nothing shows it, record "assumed 3.10, unverified" in
    the decisions section rather than submitting a job); (g) re-run the resolver dry-run of design 2.3
    for both targets and store the two `--report` JSON files under `$env:TEMP` (not committed) for task
    2.1 and 5.1. Delegate: orchestrator (reads), `terraform` (plan), `python-haiku` (pytest, resolver).
    Verify: outputs quoted in the decisions section.
    - _Requirements: R1, R7, R8_
  - [ ] 1.3 **Alarm, metric and trigger-wiring check (read-only):** also read the S3 notification configuration of the sync-output bucket and the EventBridge rules / SNS topics that could fire on writes under contacts/ (record the result for 6.2 and 7.4).  read `infra/modules/**/monitoring.tf` and
    `aws cloudwatch describe-alarms` for alarms on `ProductsWritten`, Batch job failures and Lambda errors;
    state whether a replay with a new `ContactId` value can trip or mask any of them (design 5.6
    pre-condition) and whether a failed replay job would page the owner. Delegate: orchestrator. Verify:
    list of alarms with their dimensions.
    - _Requirements: R7.2, R8_

## Stage 1 - Test environment and compatibility scan (nothing deployed)

- [ ] 2. **Pinned 3.14 test environment**
  - [ ] 2.1 `tests/requirements.txt` (header: interpreter 3.14, generation date, regeneration command;
    exact pins incl. transitives from the win_amd64 report of task 1.2g; `pywin32; sys_platform ==
    "win32"`), `.gitignore` gains `test_env314/`. Build `py -3.14 -m venv test_env314` and install with
    `--only-binary=:all:`. Delegate: `python` (file), `python-haiku` (venv build). Verify:
    `./test_env314/Scripts/python.exe -m pip check` clean; `--version` = 3.14.x; the file has no
    unpinned line.
    - _Requirements: R4.1_
  - [ ] 2.2 Full suite on `test_env314` (`-p no:cacheprovider -p no:warnings -q`, hypothesis storage
    redirected to `$env:TEMP` so the worktree stays clean): expect **737 passed, 3 skipped**, the same 3
    skips. Delegate: `python-haiku`. Verify: summary line and skip reasons quoted; `git status` shows no
    stray `.hypothesis` / cache files.
    - _Requirements: R4.2, R10.1_
  - [ ] 2.3 Compatibility scan on 3.14: `python -W error::SyntaxWarning -m compileall -q lambdas scripts
    tests docker` (PEP 765 `finally` warnings and any new SyntaxWarning); `pytest -W
    error::DeprecationWarning` run to list deprecations that become errors in later versions (report
    only, not a gate); grep for APIs removed in 3.14 and 3.13 (design F9 list, plus `ast.Num`-style
    aliases, `asyncio` policy classes, `locale.getdefaultlocale`, `datetime.utcnow` use). Findings are
    listed with file and line; each is fixed in 3.1 or recorded as a follow-up. Delegate: `python-haiku`
    (runs), `python` (fixes). Verify: scan output quoted, "no findings" or the list.
    - _Requirements: R4, R10.1_

## Stage 2 - Code and Terraform as commits (plan only, nothing applied)

- [ ] 3. **Handlers and the runtime contract guard**
  - [ ] 3.1 `runtime_info` cold-start line in the six handlers (`aggregation_trigger`, `contact_scheduler`,
    `data_processor`, `network_canary` (python only), `receiver_arm`, `viirs_visualizer`) plus `caplog`
    tests (line emitted at import; no ARN/account id/credentials); docstrings "Python 3.12 runtime" ->
    3.14. Fix any 2.3 finding in the same change when it touches these files. Delegate: `python`.
    Verify: new tests green on `test_env314`; revert check (remove the line -> the test fails);
    existing handler tests unchanged and green.
    - _Requirements: R2.3, R2.4_
  - [ ] 3.2 `tests/test_python_runtime_contract.py`, parts 1, 4 and 5 of design 5.2 (interpreter == HIGHEST declared Lambda runtime minor, every declared runtime in {3.12, 3.14}; receiver scripts parse with `feature_version=(3, 9)`; SDR-image scripts parse
    with `(3, 10)`; the PEP 649 note). Part 2 and 3 are added in 5.1 when the Dockerfile exists.
    **Commit it together with the Terraform strings of 4.1** so it never fails on a tree where both sides
    still say 3.12 (the strict all-equal test comes with 4.2, so no commit has a failing guard). Delegate: `python`. Verify: green on `test_env314` after 4.1; with `test_env` (3.12) it
    FAILS with the lesson message (record it); revert checks: edit one `runtime` string, add a `match`
    statement to a copy of a receiver script, add a 3.11-only syntax to a copy of an SDR-image script ->
    each fails the matching test.
    - _Requirements: R4.3, R5.1, R5.2, R5.3_

- [ ] 4. **Terraform runtime strings (plan-only, two commits)**
  - [ ] 4.1 **Batch B commit:** `runtime = "python3.14"` in `contact_scheduler/main.tf`,
    `sdr_pipeline/lambda.tf` (aggregation_trigger), `viirs_visualization/main.tf` (+ the header comment
    line), `processing_pipeline/main.tf` (data_processor, count 0 module). ASCII only. Delegate:
    `terraform` (plan-only). Verify: `terraform validate`, `fmt -check`, `plan`: **0 add, 3 change, 0
    destroy**, each change is `runtime` and `source_code_hash` in place, no `forces replacement`;
    `tests/test_terraform_ascii.py` green. Note: validate does not check the runtime value (design F11);
    the botocore enum check (`python3.14` present in the venv's botocore) is recorded.
    - _Requirements: R2.1, R2.2, R6.1, R6.2, R6.4_
  - [ ] 4.2 **Batch C commit (separate commit, made at the START of Stage 5, after Apply B is applied and verified, and not before D8 ordering allows; the Apply B plan therefore sees only Batch B):** also adds `test_all_runtimes_equal` (strict) to the guard test in the same commit. `runtime = "python3.14"` in
    `sync_pipeline/lambda.tf` (receiver_arm) and `sync_pipeline/network_canary.tf`. Delegate: `terraform`
    (plan-only). Verify: plan **0 add, 2 change, 0 destroy**, same shape; full guard test green (strict test included); if the D8 branch has changed
    `network_canary.tf` in the meantime, rebase and re-plan (design 6.2).
    - _Requirements: R2.1, R2.2, R6.1, R6.2_
  - [ ] 4.3 Checkov on the changed Terraform via `security-scanner` (HIGH and CRITICAL block; no new
    `checkov:skip` without a justification); full `pytest` on `test_env314` green. Delegate:
    `security-scanner`, `python-haiku`. Verify: outputs quoted.
    - _Requirements: R10.1, R10.2, R10.3_

## Stage 3 - Render image (no Terraform; AWS writes are gated)

- [ ] 5. **Image sources and the comparison tool (no AWS)**
  - [ ] 5.1 `docker/viirs-visualization/requirements.txt` (generated from the manylinux report of 1.2g:
    ten direct packages and transitives pinned, header with command and date),
    `docker/viirs-visualization/smoke_imports.py` (design 5.4), Dockerfile: `FROM
    python:3.14-slim-trixie`, `pip install --no-cache-dir --only-binary=:all: -r ... && pip check`, the
    smoke `RUN`; apt block, Natural Earth steps, `COPY scripts/`, `MPLBACKEND` unchanged. Add parts 2 and 3
    of the guard test (base tag == runtime minor; every line pinned; every third-party import under
    `scripts/viirs/**` covered). Delegate: `python`. Verify: the smoke script runs green on `test_env314`
    (cartopy installed there); guard tests green; revert checks (unpin one line; delete one dependency ->
    the cover test names the missing distribution; `FROM python:3.12` -> base test fails).
    - _Requirements: R3.1, R3.2, R3.3, R3.4, R3.5_
  - [ ] 5.2 `scripts/compare_render_products.py` and `tests/test_compare_render_products.py` (design 5.5):
    synthetic pairs; identical, within tolerance, shifted transform, missing file, differing NaN mask,
    empty prefix. Delegate: `python`. Verify: tests green; revert check (comparison replaced by `return
    True` -> tests fail); the CLI validates its arguments (usage errors exit 2, never overwrites `--out`).
    - _Requirements: R7.3, R10.1_
  - [ ] 5.3 Commit the image sources and tools (own commits), push is the owner's (OQ-8). Hand the owner
    the branch name and what to push. Delegate: orchestrator. Verify: `git log` lines quoted.
    - _Requirements: R3_

- [ ] 6. **Build, replay, compare, decide (GATED; every step needs the freeze check)**
  - [ ] 6.1 **CHECKPOINT - owner agreement (blocking).** Show: the freeze result; the list of AWS writes
    (ECR `put-image` anchor tag, one CodeBuild build (<= 3 pushes budget), two or more `batch submit-job`,
    S3 writes under two replay prefixes only, CloudWatch metrics for two replay ids); cost estimate (two
    renders on the render queue plus a ~600 MB image push; the replays read 8.6 GiB; no new storage beyond
    the replay products, ~4 GB each with GeoTIFF, deleted after review); the rule that the owner books
    nothing from the build start to the decision. Delegate: orchestrator.
    - _Requirements: R8.1, R9.3_
  - [ ] 6.2 **R0 replay with the CURRENT image** (after it, and BEFORE the build of 6.3: read the R0 job log; if the Python version is not shown, add the version line to ender_entrypoint.sh in the same image change so it is inside the 3-push budget; record the decision) (`CONTACT_ID=py312-replay-16b87802`, environment per
    design 5.6; the exact values are read from the orchestrator's environment and the 2026-12-16 job, not
    guessed). Evidence: `render_entrypoint.sh complete`, 3 composites x png/tif/json with fresh timestamps,
    `ProductsWritten` > 0 after the upload for the replay id. Then
    `compare_render_products.py` R0 vs production (id normalised). The numbers are the noise floor; show
    them to the owner and fix the gates (OQ-4). Delegate: orchestrator (AWS), `python-haiku` (compare).
    Verify: outputs and the report quoted; if R0 differs from production beyond noise, STOP: the replay
    method or the baseline is wrong, nothing is built.
    - _Requirements: R7.2, R7.3_
  - [ ] 6.3 **Anchor, build, confirm.** `ecr put-image` the current manifest as `py312-last-good`
    (record the digest `sha256:144bb842...` or the one found in 1.2); owner has pushed the branch; `aws
    codebuild start-build --project-name groundstation-noaa20-viirs-docker-build --source-version
    <branch>`; poll to completion; confirm `latest` `imagePushedAt` advanced and the CodeBuild log shows
    the smoke output (Python 3.14.x >= 3.14.5, pinned versions, `pip check` clean). A FAILED build leaves
    the old image: fix on the branch and retry only within the 3-push budget. Delegate: orchestrator.
    Verify: describe-images and the log lines quoted.
    - _Requirements: R3.3, R9.2, R9.3_
  - [ ] 6.4 **R1 replay with the candidate** (`CONTACT_ID=py314-replay-16b87802`, same environment as
    6.2). Same evidence as 6.2, plus the job log shows Python 3.14.x. Compare R1 vs R0 and R1 vs
    production; the owner reviews the report and opens the three PNGs. Delegate: orchestrator,
    `python-haiku`. Verify: outputs, report, owner's statement.
    - _Requirements: R7.2, R7.3_
  - [ ] 6.5 **CHECKPOINT - keep or roll back (blocking).** Keep: `latest` stays on the candidate, record the
    digest, soak. Roll back: retag `py312-last-good` as `latest` (design 5.4), confirm `describe-images`,
    record why. Either way, after the owner's agreement delete ONLY the two replay prefixes (never
    `products/2026/12/13/16b87802-...`), list the delete before running it. Delegate: orchestrator.
    Verify: `latest` digest quoted; `s3 ls` of the real products prefix unchanged (object count and
    timestamps as in 1.2d).
    - _Requirements: R7.2, R8.1, R9.2_

## Stage 4 - Apply B (contact_scheduler, aggregation_trigger, viirs_orchestrator)

- [ ] 7. **Apply B**
  - [ ] 7.1 **CHECKPOINT - plan summary and OWNER AGREEMENT (blocking).** Freeze re-check; plan on the
    branch HEAD, which at this point contains Batch B only (4.2 is committed after Apply B), so no -target; the
    apply runs from the branch and main lags live until the PR is merged (see Git hygiene; re-plan after merge =
    No changes). Base plan = No changes first. Show: 0 add, 3 change, 0 destroy, per function the changed
    attributes; the fact that `contact_scheduler`'s EventBridge rule is DISABLED and stays so; rollback =
    revert the commit. Delegate: orchestrator, `terraform` (plan).
    - _Requirements: R6.2, R6.3, R8.1_
  - [ ] 7.2 **APPLY:** save `$env:TEMP\py314-b.approved.tfplan`, apply that file as one unchained command,
    delete the file; re-plan = No changes. Delegate: orchestrator only.
    - _Requirements: R6.3_
  - [ ] 7.3 **Evidence (read-only plus safe invocations):** `get-function-configuration` of the three
    functions: `python3.14`, `LastUpdateStatus = Successful`; `viirs_orchestrator` synthetic invocation
    with a manifest key under a non-existent replay prefix: clean error path, `runtime_info` line quoted
    (python, boto3, botocore versions: **this is where the runtime-provided boto3 version is learned**,
    record it in the decisions section); `aggregation_trigger` and `contact_scheduler` are NOT invoked
    (read-back and unit tests only; `contact_scheduler` books paid contacts). Delegate: orchestrator.
    Verify: outputs quoted.
    - _Requirements: R2.2, R2.4, R2.5, R7.1_
  - [ ] 7.4 **Orchestrator end-to-end replay (OQ-6):** `s3 sync` the real contact prefix to
    `contacts/2026/12/13/py314-orch-16b87802/`, invoke the orchestrator on it, then the evidence of 6.2
    (products under the replay id, `ProductsWritten` after upload), compare vs R1; delete the copy and its
    products after the owner's agreement. Skipped if the owner chose next-contact evidence (record it). **Preceded by a CHECKPOINT with owner agreement** listing the AWS writes (S3 sync of 8.6 GiB under contacts/2026/12/13/py314-orch-16b87802/, one orchestrator invocation, Batch render job, replay products, metrics) and the expected side effects; it requires the result of 1.3 that the contacts/ prefix has no S3 notification, EventBridge rule or SNS path that dispatches real renders or pages anyone (if one exists, the copy goes to a prefix outside it or the step is skipped). The synthetic invocation of 7.3 (non-existent prefix) must be shown to submit no Batch job.
    Delegate: orchestrator, `python-haiku`. Verify: outputs quoted.
    - _Requirements: R7.5_

## Stage 5 - Apply C (receiver_arm, network_canary) - ordered after D8 per OQ-2

- [ ] 8. **Apply C and DR-3**
  - [ ] 8.1 **Prepare DR-3:** deviation table BEFORE the run in `docs/CONTACTS.md` (no satellite signal,
    test contact id, DTLS only via the canary replay, runtime is the only change since the last passed dry
    run) and how each gap is validated elsewhere (design 7); pre-flight: instance `stopped`, SSO fresh,
    freeze, D8 state recorded (its dry-run result not pending). Delegate: `docs` / orchestrator. Verify:
    entry committed before the run.
    - _Requirements: R7.4, R8.2_
  - [ ] 8.2 **CHECKPOINT - plan summary and OWNER AGREEMENT (blocking)** for Apply C: plan on the commit of
    4.2, 0 add, 2 change, 0 destroy, rollback = revert, the instance must be `stopped`. Delegate:
    orchestrator, `terraform` (plan).
    - _Requirements: R6.2, R6.3, R8.2_
  - [ ] 8.3 **APPLY:** `$env:TEMP\py314-c.approved.tfplan`, one unchained command, delete the file, re-plan =
    No changes. Delegate: orchestrator only.
    - _Requirements: R6.3_
  - [ ] 8.4 **DR-3 (orchestrator drives, real principals):** canary `dtls_replay` -> pass; real
    `receiver_arm` cold start from `stopped` with a test contact id through the state machine: C1-C7 pass,
    time-to-ready compared with the DR-1 figure (88.6 s; DR-2 only if D8 already ran it), FAILED-path variant if D8's DR-2 included it;
    `runtime_info` lines in both log groups; receiver left `stopped`. Delegate: orchestrator (+ read-only
    CloudWatch). Verify: outputs quoted; run log appended to `docs/SYNC_DRY_RUN.md`.
    - _Requirements: R7.1, R7.4_
  - [ ] 8.5 **If anything fails:** do NOT proceed to 9; propose the Apply C rollback with its own plan
    summary and agreement; record the lesson. Delegate: orchestrator, `terraform` (plan).
    - _Requirements: R9.1_

## Stage 6 - Gated: first real contact after the change

- [ ] 9. **Observe the first real contact (GATED - the owner books; this task books nothing)**
  - [ ] 9.1 When the owner reserves a contact, watch it: `receiver_arm` `runtime_info` line, time-to-ready,
    state machine, frames, aggregation, and the render on the new image: `render_entrypoint.sh complete`,
    products with fresh timestamps, `ProductsWritten` > 0 after upload (skill `validate-a-pass`,
    `scripts/verify_pass.py <contact> --date ...`), PNGs viewed. Record in `docs/CONTACTS.md`. Delegate:
    orchestrator (read-only). Verify: outputs quoted. If the owner waives the observation, record the
    waiver.
    - _Requirements: R7, R8.4_

## Stage 7 - Documentation and learning

- [ ] 10. **Docs, steering and learning backport**
  - [ ] 10.1 Update or mark superseded every stale "3.12" statement of design 13 (steering
    `aws-knowledge.md` Python Test Environment text; `aws-ground-station` skill lines 110 and 285;
    `articles/article-7-well-architected.md`; `docs/REPO_REVIEW` only marked; `docs/CONTACTS.md`;
    `docs/README.md` index lists this spec). Not the locked `sync-receiver-ddx` spec. Delegate: `docs`.
    Verify: grep output after the fix shows only marked historical passages.
    - _Requirements: R11.1_
  - [ ] 10.2 Learning backport (workflow "Continuous Learning Loop"): the seven entries of design 13, each in
    symptom / incorrect / correct / why form, in the most specific file (`rebuild-image-from-branch`,
    `terraform-aws`, `validate-a-pass`, `aws-ground-station` skills; `aws-knowledge.md`). Delegate: `docs`.
    Verify: entries present; no duplicate of an existing entry.
    - _Requirements: R11.3_
  - [ ] 10.3 `delegation-and-safety.md`: add Dockerfile, `requirements*.txt` and the image smoke script to the
    `python` agent's rows (per OQ-5). Delegate: `docs` / orchestrator. Verify: diff quoted.
    - _Requirements: R11.1_
  - [ ] 10.4 `docs/LESSONS_SYNC_FIRST_CONTACTS.md`: close the Python upgrade row with the evidence (dates,
    digests, plan shapes, DR-3, replay numbers); add rows: SDR image on Python 3.10 with unpinned pips
    (OQ-9), `aggregation_trigger` unused 60 days (OQ-7), apt GDAL libraries possibly redundant (OQ-11),
    receiver scripts stay on 3.9 (accepted debt, exit condition). Delegate: `docs`. Verify: rows present.
    - _Requirements: R11.2_

## Stage 8 - Closing tasks

- [ ] 11. **Test environment cutover (after the section 9 criteria; OQ-12)**
  - [ ] 11.1 Rebuild `test_env` on 3.14 from `tests/requirements.txt` (Remove the 3.12 venv only after the
    owner agrees; keep the 3.12 freeze in the task log so it can be recreated); delete `test_env314`;
    remove its `.gitignore` line; update the steering text to the final name. Delegate: `python-haiku`
    (venv), orchestrator (owner agreement). Verify: `./test_env/Scripts/python.exe --version` = 3.14.x;
    full suite 737+ passed, 3 skipped; guard test green.
    - _Requirements: R4.4_
- [ ] 12. **Final docs-coherence pass**
  - [ ] 12.1 Grep docs, steering, skills, scripts, tests, article and spec docs for "3.12", "python3.12",
    "python:3.12", "test_env" near runtime statements; each hit fixed or marked superseded with a pointer to
    this spec. Remove the temporary probe artefacts if any remain (`$env:TEMP\_venv314_probe`,
    `_pypi_check*.ps1`, `_resolve_*.json`, `_hyp*`). Delegate: `docs`. Verify: grep output shows only marked
    historical passages.
    - _Requirements: R11.1, R11.4_
- [ ] 13. **Checkpoint - closed**
  - Full `pytest` green on the 3.14 `test_env`; `terraform validate` + `fmt` + Checkov clean; `terraform
    plan` = No changes; replay evidence, DR-3 run log and docs committed; `latest` digest and anchor digest
    recorded; PR hand-off message posted (compare link plus ready-to-paste title and description); PR
    merged by the owner; no uncommitted spec or doc drift. Delegate: orchestrator. Verify: outputs quoted.
    - _Requirements: R10.1, R11.4_

---

## Decisions on the open questions

(Empty until task 1.1. Record: question id, the owner's answer in their words, date.)

## Spec gaps and notes

- **G1 - `terraform validate` cannot catch a wrong runtime** (provider 5.100.0 accepts `python3.99`). The
  guard test and the botocore enum check stand in; a typo would surface at apply time as a Lambda API error
  (the failing function keeps its old runtime).
- **G2 - The runtime-provided boto3 version is unknown until task 7.3** (A1). Handlers only use long-standing
  APIs; if `runtime_info` shows an unexpectedly old version, record it and re-check the calls before 8.
- **G3 - Linux-only paths are not covered by the Windows suite** (SIGUSR1 tests skipped, same on 3.12 and
  3.14). Covered by the image smoke, the replay and DR-3.
- **G4 - ECR keep-5 lifecycle (any tag)** can expire the rollback anchor after more than 4 newer pushes.
  Budget: 3 pushes before the decision (OQ-10).
- **G5 - The SDR image and the receiver stay on 3.10 and 3.9.** Recorded debt, not a task here. The SDR
  image is only rebuilt if a shared `scripts/` file changes; none is expected. If one does: SDR build with
  `REPO_BRANCH` override and `--timeout-in-minutes-override 120`, confirm `imagePushedAt`.
- **G6 - Sequencing with `d8-sg-role-split`**: both touch `sync_pipeline` and the receiver dry run; do not
  interleave applies or dry runs (design 6.2).
- **G7 - `aggregation_trigger` has no invocations in 60 days**: upgraded for consistency (D-12), retirement
  is a follow-up.
- **G8 - The replay baseline depends on contact #10's inputs staying in S3** (no lifecycle rule was
  checked on the sync-output bucket); task 1.2d re-lists them.
- **G9 - Scratch artefacts from the design session** (`$env:TEMP\_venv314_probe`, `_pypi_check*.ps1`,
  `_resolve_*.json`, `_hyp*`) are outside the repo and are deleted at the end of the design step; task 12.1
  re-checks.
