# Design: Python 3.14 Runtime Upgrade (Lambdas, VIIRS render image, test interpreter)

## 1. Overview

Six Lambdas, one container image and the test interpreter move from Python 3.12 to 3.14. Two
components cannot move and keep a recorded floor: the receiver's on-instance scripts (AL2023 system
Python 3.9) and the SDR pipeline image (Ubuntu 22.04 system Python, 3.10). The change is small in
code and large in numerics: the Lambdas use only the standard library and the runtime-provided
`boto3`, so a runtime string change plus one log line is enough; the render image jumps from
numpy 1.26 / scipy 1.13 / matplotlib 3.9 / cartopy 0.23 / rasterio 1.3 to numpy 2.5 / scipy 1.18 /
matplotlib 3.11 / cartopy 0.26 / rasterio 1.5, because the old pins have no 3.14 wheels. That is where
the real risk is, so the design spends its effort there: wheel-only pinned builds, a smoke script in
the build, a replay of contact #10's stored inputs under isolated ids, and a committed product
comparison tool.

Two facts found while preparing this design shape it. First, the existing test venv already runs
numpy 2.5.0 while the render image runs numpy 1.26.4: the suite has never exercised the numerics the
image ships. The upgrade removes that gap (same versions in tests and image). Second, the full suite
already passes on Python 3.14.6 with cp314 wheels (737 passed, 3 skipped, identical to 3.12), so the
code needs no source change for the interpreter; what needs proof is the image's behaviour.

Stack (locked once approved): Python 3.14 (Lambda `python3.14` on AL2023, `python:3.14-slim-trixie`
image, local 3.14.x venv); Terraform AWS provider 5.100.0 unchanged; pytest + Hypothesis + moto
unchanged; no new service, no new Terraform resource.

## 2. Verified facts (2026-12-16; every row has a source)

### 2.1 Lambda and Python

| # | Fact | Source |
|---|------|--------|
| F1 | `python3.14` is a supported Lambda runtime on **Amazon Linux 2023**; deprecation **Jun 30, 2029**, block create Jul 31, 2029, block update Aug 31, 2029. `python3.12`: AL2023, deprecation **Oct 31, 2028**, block create Nov 30, 2028, block update Jan 10, 2029. `python3.13` and `python3.15` are listed with the same dates as 3.14 | https://docs.aws.amazon.com/lambda/latest/dg/lambda-python.html (table), https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html |
| F2 | All supported Lambda runtimes support both x86_64 and arm64. Functions here stay x86_64 | https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html ("Supported runtimes") |
| F3 | Behaviour that matters for Python 3.12+ runtimes: JSON responses keep Unicode (already true on 3.12); the JIT compiler and free-threading are DISABLED in Lambda Python 3.13+ builds | https://docs.aws.amazon.com/lambda/latest/dg/lambda-python.html ("Disabled Python features", "Response format") |
| F4 | AWS cannot guarantee backward compatibility between major language versions; changing the runtime identifier is the customer's change. The runtime-included SDK version depends on runtime and region and is found by printing `boto3.__version__` in a function; AWS recommends bundling the SDK when control matters | https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html, lambda-python.html ("Runtime-included SDK versions") |
| F5 | Lambda only offers managed runtimes for language versions that reach long-term support; the runtime table (Jul 2029 for 3.13 to 3.15) is a forecast "subject to change" | https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html ("New runtime releases") |
| F6 | The Lambda API model in botocore 1.43.36 (the venv's) lists `python3.14` in the `Runtime` enum (not `python3.15`) | measured: `botocore.session...shape_for('Runtime').enum`, test_env, 2026-12-16 |
| F7 | Python 3.14: released 2025-10-07; upstream EOL **2030-10-31**; latest 3.14.11 (2026-12-08). 3.12: EOL 2028-10-31. 3.10: EOL **2026-10-01** (already past). 3.9: EOL 2025-10-31. 3.15: released 2026-10-09 | https://endoflife.date/api/python.json |
| F8 | Python 3.14.0 to 3.14.4 shipped an incremental garbage collector that upstream **reverted in 3.14.5** after production memory-pressure reports; 3.14.5 and later use the 3.13 generational GC | https://docs.python.org/3.14/whatsnew/3.14.html (section "gc") |
| F9 | 3.14 language changes relevant to a scan of our code: deferred evaluation of annotations (PEP 649/749), `except` without brackets (PEP 758), `return`/`break`/`continue` in `finally` now a SyntaxWarning (PEP 765), new template strings, `compression.zstd` | https://docs.python.org/3.14/whatsnew/3.14.html (summary) |
| F10 | AL2023 keeps `/usr/bin/python3` at **3.9 for the life of AL2023**; it must not be repointed; newer Pythons (3.11 to 3.15) are installable side by side as `python3.N` | https://docs.aws.amazon.com/linux/al2023/ug/python.html |

### 2.2 Terraform provider behaviour (measured)

| # | Fact | Evidence |
|---|------|----------|
| F11 | With the locked provider `hashicorp/aws 5.100.0`, `terraform validate` accepts `runtime = "python3.14"`, `"python3.15"` AND `"python3.99"`. The attribute is not validated client side, so validate/plan cannot catch a typo: the error would only come from the Lambda API at apply. Controls: the guard test (R4.3) and the botocore enum check (F6) | scratch config in `$env:TEMP`, `init -backend=false` + `validate`, 2026-12-16; scratch deleted |
| F12 | No alias, no `publish = true`, no SnapStart, no provisioned or reserved concurrency, no layers, no dead-letter config on any of the six functions; the change is an in-place `UpdateFunctionConfiguration` (+ `UpdateFunctionCode` when the zip hash changes) | `git grep` over `infra/` (2026-12-16) and `list-functions` (Layers = 0 on all five live functions) |

### 2.3 Dependencies: wheels for 3.14 (resolver evidence)

Method (CI-free, no install): `pip install --dry-run --ignore-installed --only-binary=:all:
--platform <target> --python-version 3.14 --implementation cp --abi cp314 --report out.json <pkgs>`
resolves the real wheel files for a target platform without installing.

| Target | Result (2026-12-16) |
|--------|---------------------|
| Render image (`manylinux_2_28_x86_64` / `manylinux2014_x86_64`) | All resolved to `cp314` manylinux wheels: Cartopy 0.26.0, matplotlib 3.11.2, numpy 2.5.5, pillow 13.0.0, cbor2 6.3.0, h5py 3.16.0, rasterio 1.5.2, scipy 1.18.1, pyproj 3.8.0, shapely 2.2.0, contourpy 1.4.0, kiwisolver 1.5.1, fonttools 4.69.1, charset-normalizer 3.5.3, boto3 1.45.1 / botocore 1.45.1 (pure), sgp4 2.27 (`cp311-abi3` manylinux wheel, valid on 3.14) |
| Test venv (`win_amd64`) | All resolved to `cp314` win wheels incl. moto 5.2.7, hypothesis 6.177.0, pytest 9.2.0, pywin32 312, pymupdf 2.2, python-pptx 1.0.2, lxml 6.2.1, PyYAML 6.0.5, cartopy 0.26.0 |
| Old image pins | numpy 1.26.4, scipy 1.13.0, matplotlib 3.9.0, cartopy 0.23.0, h5py 3.11.0, rasterio 1.3.10, Pillow 10.3.0, cbor2 5.6.0, sgp4 2.23: published wheels top out at `cp312` (PyPI file lists). They cannot be kept |
| glibc | `manylinux_2_28` needs glibc >= 2.28; Debian trixie (python:3.14-slim-trixie) is newer; AL2023 (Lambda) is not involved (no compiled wheel ships to Lambda) |

Probe venv `$env:TEMP\_venv314_probe` (Python 3.14.6, the resolved wheels, deleted at the end of
this design session): `pytest -p no:cacheprovider -q` on this worktree = **737 passed, 3 skipped**
in 284 s. The same suite on `test_env` (3.12.10) = **737 passed, 3 skipped** in 277 s; the 3 skips are
identical (one PEP 604 check "only fails on Python < 3.10", two POSIX-signal tests that need SIGUSR1).
Windows cannot run the SIGUSR1 tests: Linux-only behaviour is validated in the image and on the
instance, not in this suite.

### 2.4 Images

| # | Fact | Source |
|---|------|--------|
| F13 | `python:3.14-slim` exists as `3.14-slim-trixie`, amd64 among its architectures, last pushed 2026-12-11; the latest patch tags are `3.14.11-slim-trixie` (2026-12-11), `3.14.10`, `3.14.9` ...; `3.12-slim` currently equals `3.12-slim-trixie` (2026-11-28) | Docker Hub API, `library/python/tags`, 2026-12-16 |
| F14 | ECR repo `groundstation-noaa20-viirs-visualization`: tag mutability MUTABLE; lifecycle policy "Keep last 5 images", `tagStatus = any`. Same policy on `groundstation-noaa20-sdr-pipeline`. Current `latest` = `sha256:144bb842e9a8e0294f596235a3290ea9634053f937a353aba1dd9b562a5fa630`, pushed 2026-12-16 11:09:15 +01:00; five older untagged images exist | `aws ecr get-lifecycle-policy`, `describe-repositories`, `describe-images`, 2026-12-16 (read-only) |
| F15 | Render Batch job definition `groundstation-noaa20-render` (revision 2) uses `...viirs-visualization:latest` (resolved when a job starts). SDR jobs use `...sdr-pipeline:latest` (chunk rev 17, aggregation rev 3) | `aws batch describe-job-definitions`, 2026-12-16 |
| F16 | `groundstation-noaa20-viirs-docker-build`: CodeBuild image `aws/codebuild/standard:7.0`, timeout 15 min, GitHub source (`Mat0x4e/awsgroundstation`), buildspec = ECR login + `docker build -f docker/viirs-visualization/Dockerfile .` + push `:latest`. `--source-version <branch>` selects the branch. SDR project: timeout 30 min, builds by `git clone $REPO_BRANCH` (override variable, 120 min timeout) | `aws codebuild batch-get-projects`; `infra/modules/viirs_visualization/codebuild.tf`; skill `rebuild-image-from-branch` |
| F17 | The render entrypoint writes to `s3://${INPUT_BUCKET}/products/${CONTACT_DATE}/${CONTACT_ID}/` and reads from `${INPUT_PREFIX}`; `CONTACT_ID` and `INPUT_PREFIX` are independent inputs. The `ProductsWritten` metric uses dimension `ContactId=${CONTACT_ID}` and is emitted after the upload | `scripts/viirs/render_entrypoint.sh` lines 49-51, 106-130, 219-241, 301-302 |
| F18 | Contact #10 inputs: `s3://groundstation-noaa20-sync-output-471112743408/contacts/2026/12/13/16b87802-bf7a-45b3-8624-e5fc7e69516d/sdr/` = 208 objects, 8.6 GiB; products of that contact (3 composites x png/tif/json, ~1.9 GB of tif) at `products/2026/12/13/<id>/`, timestamp 2026-12-16 11:15:48 | `aws s3 ls --summarize`, 2026-12-16 (read-only). The SDR output bucket `groundstation-noaa20-sdr-output-471112743408` holds no December contact |

### 2.5 Account state (read-only, 2026-12-16)

| Item | Value |
|------|-------|
| Lambdas with a `python3.12` runtime | 5 live, x86_64, 0 layers: viirs-orchestrator (512 MB/60 s), demo-contact-scheduler (256/60), sync-network-canary (128/60), aggregation-trigger (256/300), sync-receiver-arm (256/540). Also `aws-controltower-NotificationForwarder` (python3.13, AWS-managed, not ours) |
| `data_processor` Lambda | not deployed (`enable_processing_pipeline = false`) |
| Invocations, last 60 days | receiver_arm 19, viirs_orchestrator 7, **aggregation_trigger 0** |
| `contact_scheduler` | EventBridge rule `scheduler-cron` is **DISABLED** (`cron(0 6 ? * MON-FRI *)`); the handler calls `ReserveContact` (paid) |
| Contacts SCHEDULED / SCHEDULING in the next 30 days | none |

## 3. Inventory (R1)

| # | Component | Interpreter today | Dependencies | Disposition |
|---|-----------|-------------------|--------------|-------------|
| 1 | Lambda `contact_scheduler` (`lambdas/contact_scheduler/handler.py`, module `contact_scheduler`) | python3.12 | stdlib + runtime boto3 (`requirements.txt` lists boto3, not packaged) | IN SCOPE. Cron DISABLED. Never invoke |
| 2 | Lambda `data_processor` (module `processing_pipeline`, count 0) | python3.12 | stdlib + boto3 | IN SCOPE (source only; no live resource) |
| 3 | Lambda `viirs_orchestrator` (`lambdas/viirs_visualizer/`, uses `from __future__ import annotations`) | python3.12 | stdlib + boto3 | IN SCOPE |
| 4 | Lambda `aggregation_trigger` (`lambdas/aggregation_trigger/`) | python3.12 | stdlib + boto3 | IN SCOPE (0 invocations in 60 days; OQ-7) |
| 5 | Lambda `receiver_arm` (`lambdas/receiver_arm/`, sync_pipeline) | python3.12 | stdlib + boto3 | IN SCOPE, live-contact critical (Apply C) |
| 6 | Lambda `network_canary` (`lambdas/network_canary/`, sync_pipeline, TEMPORARY) | python3.12 | stdlib only | IN SCOPE (Apply C); D8 also edits it |
| 7 | VIIRS render image (`docker/viirs-visualization/Dockerfile`; runs `scripts/viirs/**` via `render_entrypoint.sh`, Batch job `groundstation-noaa20-render`) | `python:3.12-slim` | cartopy, matplotlib, numpy, Pillow, cbor2, sgp4, h5py, rasterio, scipy, boto3 (pinned old) | IN SCOPE |
| 8 | SDR pipeline image (`docker/sdr-pipeline/Dockerfile`, Ubuntu 22.04, `python3` + `pip3` unpinned: sgp4, pyorbital, boto3, numpy, requests; runs `iq_extract.py`, `rtstps_process.py`, `cspp_process.py`, buildspec scripts) | Ubuntu 22.04 system Python (3.10; confirmed in task 1.2) | unpinned | FLOOR 3.10. Upstream 3.10 EOL was 2026-10-01 (F7): follow-up row, OQ-9. Rebuilt only if a shared script changes |
| 9 | CodeBuild images: `aws/codebuild/standard:7.0` for both image-build projects (docker only, no Python in the buildspec); `lut_cache` and aggregation CodeBuild use the SDR image | n/a / 3.10 | none | OUT (no Python executed from the standard image) / FLOOR |
| 10 | Receiver on-instance scripts: `sync_receiver_listen.py` (systemd `ExecStart=/usr/bin/python3`), `sync_receiver_inject.py`, Python heredocs in `sync_receiver_health.sh` / `_provision.sh` / `_finish.sh` | AL2023 system Python 3.9 (F10) | stdlib | FLOOR 3.9, explicitly OUT of the upgrade (D2). See 5.7 |
| 11 | Legacy: `processing/Dockerfile` + `processing/buildspec*.yml` (`runtime-versions: python: 3.12`), `buildspecs/*.yml`, `scripts/ec2_satdump_userdata.sh` | various | unpinned | OUT. Not referenced by `infra/` (grep 2026-12-16); `enable_processing_pipeline = false` |
| 12 | Operator box: system Python 3.14.6 (`python`), `py -3.12` also installed; `.venv-maps` (3.14.6, `scripts/slides/requirements.txt` already pinned for 3.14); AWS CLI v2 bundles its own Python | 3.14.6 | | OUT (already 3.14); operator scripts (`verify_pass.py`, `plan_pass.py`, `scripts/slidedeck/**`, ...) run on 3.14 today |
| 13 | Test venv `test_env` | 3.12.10, no requirements file | boto3 1.43.36, numpy 2.5.0, scipy 1.18.1, matplotlib 3.9.0, h5py 3.16.0, rasterio 1.5.2, moto 5.2.2, ... | IN SCOPE (rebuilt, pinned) |

Not Python runtimes but affected by the text change: Terraform comments and handler docstrings that
say "Python 3.12 runtime" (`lambdas/aggregation_trigger/handler.py:6`, `lambdas/receiver_arm/handler.py:20`,
`infra/modules/viirs_visualization/main.tf:5`).

## 4. Decisions

| Id | Decision | Reason |
|----|----------|--------|
| D-1 | 3.14 everywhere in scope (Lambdas, render image, test venv). No 3.13 step | Owner decision D1; 3.13/3.14/3.15 share the 2029-06-30 date (F1); 3.14 has the longest upstream life of the three that Lambda lists besides 3.15 (F7) |
| D-2 | Render image deps: exact pins in `docker/viirs-visualization/requirements.txt`, installed with `--only-binary=:all:` and checked by `pip check` | Slim image has no compiler; a source build would hide a missing wheel for minutes and produce a different binary |
| D-3 | Base `python:3.14-slim-trixie` (not `3.14.11-...`) | Patch floats (security) but the Debian release is fixed; the build log records the exact patch and the smoke script enforces >= 3.14.5 (F8) |
| D-4 | No Terraform for the image. Build the candidate straight to `latest` under a freeze, validate with replays, roll back by retag | Keeps the replay on the exact live job definition, queue and principals (D6); avoids two extra applies and a temporary job definition. Cost: the live tag is the candidate until the decision (OQ-3 offers the alternative) |
| D-5 | Replays use `CONTACT_ID = py312-replay-<id>` / `py314-replay-<id>` with `INPUT_PREFIX` = the real contact's prefix | F17: no input copy, outputs isolated under their own `products/<date>/<id>/`, metric series isolated by `ContactId` |
| D-6 | Product comparison is a committed script with tests, thresholds calibrated on R0 vs production first | The numeric jump is large (numpy 1 to 2, matplotlib 3.9 to 3.11); "looks the same" is not evidence |
| D-7 | `runtime_info` cold-start log line in all six handlers | Only way to learn the runtime-provided boto3 version (F4) and to prove the runtime from logs, without creating a probe function |
| D-8 | Guard test ties interpreter, Terraform runtime strings, the Dockerfile base and the pins file together; floors enforced by AST `feature_version` | Turns the steering lesson into a failing test; works at every migration stage with the matching venv |
| D-9 | Two Lambda applies: B (non-sync: contact_scheduler, aggregation_trigger, viirs_orchestrator) and C (sync: receiver_arm + network_canary), each batch its own commit, and the Batch C commit is made only AFTER Apply B is applied and verified (start of Stage 5), so the tree at Apply B contains only batch B and a plan on HEAD shows exactly 3 changes | Blast radius: C touches the live-contact path and shares a module and a file with D8; B does not. No `-target` needed because Batch C is not yet in the tree when Apply B is planned |
| D-10 | `test_env` migration: build `test_env314` beside the old venv, validate, rebuild `test_env` on 3.14 after the cutover criteria (section 9) | A Windows venv is not relocatable; the 3.12 venv is the cheap fallback until then |
| D-11 | The receiver's scripts and the SDR image stay on their floors; no side-by-side `python3.14` on the DDX AMI | F10: system Python stays 3.9; installing 3.14 at boot adds a dnf dependency and time to the PREPASS path (time-to-ready about 89 s) for no benefit; the AMI is a pinned shared image |
| D-12 | `aggregation_trigger` gets the runtime string like the others | A runtime string is the cheapest consistent state; retiring is a separate change (OQ-7) |

## 5. Detailed design

### 5.1 Test interpreter and requirements

New file `tests/requirements.txt` (header comment: interpreter 3.14; install command; generation
date). Content: exact pins of the direct dependencies taken from the dry-run resolution (section 2.3,
win_amd64 list): boto3, moto, hypothesis, pytest, numpy, scipy, h5py, rasterio, matplotlib, pillow,
cbor2, sgp4, requests, pyyaml, jsonpath-ng, responses, python-pptx, xlsxwriter, lxml,
pymupdf, `pywin32; sys_platform == "win32"`, cartopy. Transitives are pinned too (the report lists
~65): the file is the lock. Regeneration command is in the header.

Build: `py -3.14 -m venv test_env314`, `test_env314\Scripts\python.exe -m pip install --only-binary=:all:
-r tests\requirements.txt`, then `python -m pytest -p no:cacheprovider -q`. Expected: 737 passed, 3
skipped (the 3 skips are the same). `.gitignore` gets `test_env314/` (today only `test_env/`).

Version drift note: pins resolved on 2026-12-16 move; the file is regenerated, not hand-edited, and
the guard test only reads its header, not versions.

### 5.2 Guard test `tests/test_python_runtime_contract.py` (python agent)

Source-level reads only, anchored on `Path(__file__).resolve().parents[1]`, no AWS call.

1. `test_interpreter_matches_lambda_runtime`: collect every `runtime\s*=\s*"python3\.(\d+)"` from
   `infra/**/*.tf`; assert each is in the allowed set {3.12, 3.14} and that `sys.version_info[:2]` equals the HIGHEST declared minor (so the guard holds on the Batch B commit, where Batch C strings are still 3.12). `test_all_runtimes_equal` (strict: all declared strings equal) is added in the SAME commit as the Batch C strings (task 4.2), so no commit in the history has a failing guard. Failure
   message: "test interpreter X != declared runtime Y; rebuild the venv (aws-knowledge.md, Python Test
   Environment)".
2. `test_render_image_base_matches_runtime`: `FROM python:3.N...` in the render Dockerfile equals the
   Lambda runtime minor.
3. `test_render_requirements_pinned_and_cover_imports`: every non-comment line of
   `docker/viirs-visualization/requirements.txt` is `name==version`; every third-party top-level import
   found by `ast` under `scripts/viirs/**` (excluding stdlib via `sys.stdlib_module_names` and the repo's
   own packages) maps (import name to distribution name table in the test) to a pinned distribution.
4. `test_receiver_scripts_parse_on_py39` and `test_sdr_image_scripts_parse_on_py310`: `ast.parse(text,
   feature_version=(3, 9))` / `(3, 10)` over explicit lists. The SDR list is: `iq_extract.py`,
   `rtstps_process.py`, `cspp_process.py`, `geolocation.py`, `generate_manifest.py`, `publish_metrics.py`,
   `download_chunk_metadata.py`, `vita49_extract.py` (derived from `batch_compute/main.tf`,
   `buildspecs/*.yml`; the test also asserts that each file exists so the list cannot rot silently).
   The receiver list adds the `from __future__ import annotations` assertion (existing tests in
   `test_sync_receiver_listen.py` / `_inject.py` already do this; the new test does not duplicate them,
   it references them in its docstring).
5. `test_why_runtime_cannot_detect_pep604_on_314`: documents (docstring + one assertion that
   `annotationlib` exists) that on 3.14 annotations are lazily evaluated (PEP 649), so executing
   receiver code on 3.14 can never reproduce the 3.9 crash; the AST guard is the control.

Revert checks recorded in the task: change one `runtime` string, change the Dockerfile `FROM`, add an
unpinned line, add a `match` statement to a receiver script copy; each must fail the matching test.
The guard lands in the same commit as the Terraform strings (stage 2), so it never fails on a tree
where both sides still say 3.12 and the 3.12 venv is used.

### 5.3 Lambdas

Source change in each of the six handlers (python agent): at module import, one line

```python
logger.info("runtime_info python=%s boto3=%s botocore=%s",
            sys.version.split()[0], boto3.__version__, botocore.__version__)
```

(`import sys, botocore` added; `network_canary` has no boto3 and logs `python` only). Test per handler
with `caplog`: the line is emitted at import and contains no `Authorization`, account id or ARN. The
docstrings that say "Python 3.12 runtime" are updated.

Terraform (terraform agent, plan-only): `runtime = "python3.14"` in the six resources (data_processor in
a count-0 module; the comment at `viirs_visualization/main.tf:5`). Because `handler.py` changes, the zip
hash changes: each live function shows `runtime` and `source_code_hash` as in-place updates.

Apply B: contact_scheduler, aggregation_trigger, viirs_orchestrator. Expected plan: **0 add, 3 change,
0 destroy**. Apply C: receiver_arm, network_canary (`count` 1). Expected plan: **0 add, 2 change, 0
destroy**. Pre-condition for each: `terraform plan` on the base commit = No changes (otherwise another
change is in the tree).

Evidence after each apply (all read-only plus the invocations below):

| Function | Evidence |
|----------|----------|
| contact_scheduler | `get-function-configuration` Runtime = python3.14, `LastUpdateStatus = Successful`; unit tests. **Never invoked** (ReserveContact). The `runtime_info` line appears at its next real invocation (cron DISABLED; first run is the owner's) |
| aggregation_trigger | configuration read-back; unit tests; no invocation (0 in 60 days, it starts an EC2 instance and issues SSM) |
| viirs_orchestrator | configuration read-back; synthetic invocation with a manifest key under a replay prefix that does not exist (clean `ClientError` path logged, `runtime_info` present); then the end-to-end replay of 5.6 step 7 (OQ-6) |
| receiver_arm, network_canary | the DR-3 dry run (section 7): real `receiver_arm` cold start from `stopped` with a test contact id, canary `dtls_replay`, `runtime_info` lines in both log groups, C1-C7 pass and time-to-ready compared with the DR-1 figure (88.6 s; DR-2 only if D8 has already run it, OQ-2) |

Runtime-provided boto3: read from `runtime_info` after Apply B and recorded in the spec's decisions
section and in `docs/`. If a handler calls an API that the runtime boto3 does not know, the handler's
own tests cannot see it (tests use the venv's boto3 1.45.x): the current calls (`list_contacts`,
`reserve_contact`, `start_instances`, `send_command`, `describe_*`, `put_metric_data`, `submit_job`,
`start_build`) are long-standing and are confirmed by the `runtime_info` version being >= the venv
version used when the code was written, or documented otherwise.

### 5.4 Render image

`docker/viirs-visualization/Dockerfile` changes (python agent as nearest owner; OQ-5):

```dockerfile
FROM python:3.14-slim-trixie
# ... apt block unchanged ...
COPY docker/viirs-visualization/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --only-binary=:all: -r /tmp/requirements.txt && pip check
# Natural Earth steps unchanged
COPY docker/viirs-visualization/smoke_imports.py /tmp/smoke_imports.py
RUN python /tmp/smoke_imports.py
# Pipeline scripts, MPLBACKEND unchanged
```

The build context stays the repository root (buildspec: `docker build -f docker/viirs-visualization/Dockerfile .`),
so the two `COPY` paths are valid. No heredoc is used (the CodeBuild Docker may lack BuildKit).

`requirements.txt` (generated, not hand-typed): the report of the manylinux resolution in section 2.3
for the ten direct packages, transitive packages pinned, `--only-binary` enforced at install time. Header
comment records the generation command and date. Dropped from the direct list: nothing. `requests`
is not added (not imported under `scripts/viirs/**`).

`smoke_imports.py` (stdlib + the stack): prints Python and every package version; asserts
`sys.version_info >= (3, 14, 5)`; imports numpy, scipy.interpolate, matplotlib (Agg backend), cartopy.crs
and `cartopy.io.shapereader`, h5py, rasterio, PIL, cbor2, sgp4.api, pyproj, shapely, boto3; draws a
trivial Agg figure into a `BytesIO`; `pyproj.Transformer.from_crs(4326, 3857)` round trip;
`rasterio.crs.CRS.from_epsg(4326)`; writes and reads an in-memory h5py file; exits non-zero with the
failing item. This catches wheel-bundled GDAL/PROJ versus apt `libgdal-dev`/`libproj-dev` conflicts at
build time (risk R-5).

Build procedure, order and constraints (skill `rebuild-image-from-branch`):

1. Pre-check (read-only): freeze; `describe-images` digest still `sha256:144bb842...` (else re-record);
   count of images in the repo (6 listed; the lifecycle expires beyond 5).
2. Anchor: `aws ecr put-image` re-tags the current manifest as `py312-last-good` (an ECR write, agreed).
3. Owner pushes the branch to GitHub (A4).
4. `aws codebuild start-build --project-name groundstation-noaa20-viirs-docker-build --source-version <branch>`;
   the build is 15 minutes max; wheel installs make it shorter than before. The project pushes `:latest`
   only. The viirs project does NOT use `REPO_BRANCH` (that is the SDR project).
5. Confirm the push time of `latest` advanced AND the build log shows `smoke_imports` output with
   Python 3.14.x and the pinned versions. A FAILED build silently leaves the old image.
6. ECR lifecycle trap (F14): policy = keep 5, any tag. A tag does not protect an image. The anchor
   survives only while at most 4 newer images are pushed. **Budget: at most 3 pushes** (candidate +
   two fixes) before the keep-or-roll-back decision; if a 4th is needed, stop and decide OQ-10 (exempt a
   `keep-` tag in the lifecycle) first, or copy the anchor out.
7. SDR image: rebuilt only if a shared `scripts/` file changes (it bakes `COPY scripts/`). The expected
   change set touches no shared script. If it does: SDR build with `--environment-variables-override
   name=REPO_BRANCH,...` and `--timeout-in-minutes-override 120` (push outlives the 30-minute timeout),
   confirm `imagePushedAt` advanced; do the SDR build first, it is the longer one.

Rollback of the image: `aws ecr batch-get-image` the manifest of `py312-last-good`, `aws ecr put-image
--image-tag latest --image-manifest ...`; verify `describe-images` shows `latest` on the anchor digest. No
rebuild, seconds. The job definition needs no change (resolves the tag at job start).

### 5.5 Product comparison tool `scripts/compare_render_products.py` (python agent)

Inputs: `--baseline s3://.../products/<date>/<idA>/ --candidate s3://.../products/<date>/<idB>/`
(or two local directories for tests), `--strip-id-a`, `--strip-id-b` (filename normalisation: names are
`viirs_nasa_<product>_<CONTACT_ID>.<ext>`), `--out report.json`. Validation: both prefixes must exist and
be non-empty (exit 2 with a message otherwise); unknown extensions are listed, not ignored.

Checks, per product after id normalisation:

- File set equal (`png`, `tif`, `json` of false_color, true_color, thermal). A missing or extra file is a FAIL.
- PNG: decode with Pillow; same size and mode (else FAIL); per-channel mean absolute difference and the
  fraction of pixels with any channel differing by more than 8 (of 255).
- GeoTIFF: `rasterio`: same CRS, transform, shape, dtype, nodata; `np.allclose(a, b, rtol, atol,
  equal_nan=True)` and the maximum absolute difference per band. Streamed by windows (the files are 390
  to 780 MB; 8 vCPU / 30 GiB on Batch but the tool must also run on the operator box).
- JSON sidecar: parsed; keys equal; values equal except an explicit ignore list (timestamps,
  `renderer_version`-type fields; the list is fixed in the test after reading a real sidecar).

Calibration (the answer to OQ-4): step R0-vs-production first (same code, same libraries, different run):
the measured difference is the noise floor. Proposed gates, to be confirmed by the owner after seeing the
R0 numbers: GeoTIFF `rtol 1e-4, atol 1e-3` with equal NaN masks; PNG mean abs diff <= 1.0 and <= 0.5 % of
pixels over 8 levels; JSON equal. R1-vs-R0 outside the gates is not an automatic failure: the report is
reviewed by the owner (a matplotlib 3.9 to 3.11 default change can shift text or colour bars legitimately),
and the product is viewed (PNG opened) as the human check. The tool's exit code is advisory; the evidence
is the numbers and the viewed images.

Tests (`tests/test_compare_render_products.py`): synthetic PNG/GeoTIFF pairs created with Pillow /
rasterio in `tmp_path`: identical = pass; one pixel changed within tolerance = pass; shifted
transform = FAIL; missing file = FAIL; NaN mask differs = FAIL; empty prefix = exit 2. Each test fails if
the comparison function is replaced by `return True` (revert check).

### 5.6 Replay procedure (verify-by-evidence plan for the image)

Pre-conditions: freeze check; A2 re-listed; the render job definition is `groundstation-noaa20-render`
(rev 2) on the queue used by the orchestrator; alarms on `ProductsWritten` and Batch failures
inspected (task 1.3) so a replay id cannot page the owner (a metric series with a new `ContactId` is not
an existing alarm's dimension; confirm before the first run).

For each replay, `aws batch submit-job` with `--container-overrides` environment (the same keys as the
orchestrator sets, per the job definition and skill `validate-a-pass`): `RENDER_BRANCH=nasa`,
`INPUT_BUCKET=groundstation-noaa20-sync-output-471112743408`,
`INPUT_PREFIX=contacts/2026/12/13/16b87802-bf7a-45b3-8624-e5fc7e69516d`,
`CONTACT_ID=<replay id>`, `CONTACT_DATE=2026/12/13`, `KMS_KEY_ID=<as the orchestrator>`,
`ENABLE_GEOTIFF=true`, `ENABLE_DESTRIPE=<as the orchestrator>` (the exact values are read from the
orchestrator's environment and the 2026-12-16 run, not guessed: task 6.2).

1. **R0 (old image, before any push):** `CONTACT_ID=py312-replay-16b87802`. Proves the replay method,
   gives the noise floor. Compare R0 vs production products of the real id (id normalised).
2. Anchor, build, confirm (5.4).
3. **R1 (candidate, now `latest`):** `CONTACT_ID=py314-replay-16b87802`, same environment.
4. Evidence for each replay: job `SUCCEEDED` is not accepted alone; require `render_entrypoint.sh
   complete` in `/aws/batch/groundstation-noaa20-render`, the 3 composites (png, tif, json) under
   `products/2026/12/13/<replay id>/` with fresh timestamps, and `ProductsWritten` > 0 for the replay
   `ContactId` published after the upload (read with `get-metric-statistics`; a dispatch-time read is
   always 0). The Python version appears in the job log (`smoke`/entrypoint prints it; added to the
   entrypoint log line only if the existing log does not show it; task 6.2 reads the R0 job log BEFORE the build, and if the version is absent the entrypoint line is added to `render_entrypoint.sh` in the same image change (committed before the build) so it is inside the 3-push budget, never as a later extra push).
5. Compare R1 vs R0 (and R1 vs production). Owner reviews the report and opens the three PNGs.
6. Decision: keep (build stays `latest`) or roll back (5.4). Either way the replay prefixes are listed
   and, after the owner's agreement, deleted (`aws s3 rm --recursive` on the two replay prefixes only;
   never on `products/2026/12/13/16b87802-...`).
7. Orchestrator end-to-end (after Apply B, OQ-6): `aws s3 sync` the real `contacts/.../<id>/` to
   `contacts/2026/12/13/py314-orch-16b87802/` (8.6 GiB, same region, no transfer cost; the checkpoint of task 7.4 lists these writes and the trigger-wiring result of task 1.3 first), invoke the
   orchestrator with `{bucket, key: contacts/2026/12/13/py314-orch-16b87802/manifest.json}` or the event
   shape the handler expects (read at task time; the key must resolve to `sdr/` for the nasa path), then
   the same evidence as step 4, then delete the copy and the products.

Isolation guarantees: output prefix and metric dimension are derived from `CONTACT_ID` only (F17); the
real contact's `products/` and `superseded/` prefixes are never written (the `handle_failed_products`
supersede logic operates on the replay's own destination).

### 5.7 Floors that stay

Receiver: `sync_receiver_listen.py` runs under systemd with `/usr/bin/python3` = 3.9 (F10). It stays on
the floor because (a) AWS states system Python is 3.9 for the life of AL2023 and must not be repointed,
(b) 3.14 is installable side by side but would add a package install to the boot path of a pinned shared
AMI with a measured ~64 s boot and ~89 s time-to-ready budget, and (c) the scripts are stdlib-only, so
nothing is gained. Upstream 3.9 is past EOL (2025-10-31, F7); the system package is maintained by AWS with
AL2023. This is recorded as an accepted deviation (row in the lessons file), with the exit condition "AWS
ships a newer system Python or the DDX AMI is replaced".

SDR image: Ubuntu 22.04 system Python (3.10 to be confirmed in task 1.2 by a read of the image or a Batch
log). Its pips are unpinned, so a rebuild resolves whatever supports 3.10 on that day (`pyorbital 1.14`
alone requires >= 3.12 per PyPI metadata, so a fresh build already differs from the last one built
2026-11-20). Follow-up, not in this change: pin the SDR image and plan its base-OS move (OQ-9).

## 6. Apply plan and expected plan shapes (R6)

| Step | What | Terraform | Resources replaced |
|------|------|-----------|--------------------|
| 0 | Test venv, guard test, handler log line (code only) | none | none |
| Image | ECR anchor tag, CodeBuild build, replays | none | none (the ECR image content changes; `latest` moves) |
| Apply B | 3 live Lambdas in place | `runtime` + zip hash | none |
| Apply C | 2 live Lambdas in place (sync_pipeline) | `runtime` + zip hash | none |

Order: stage 1 (venv + guard prep) -> stage 2 (code and Terraform edits as commits, plan-only) ->
image (stage 3) -> Apply B (stage 4) -> D8 Step B done or consciously interleaved (OQ-2) -> Apply C
(stage 5). The image can run before or after Apply B; it comes first because it carries the numeric risk
and its rollback is the cheapest.

### 6.1 Per-apply procedure (orchestrator)

Freeze check; `terraform plan` on the base = No changes; plan on the batch commit; shape check; plan
summary shown; owner agreement in the conversation; save `$env:TEMP\py314-<b|c>.approved.tfplan`; apply
that file as one unchained command; delete the plan file; re-plan = No changes; read-back; evidence of 5.3.

### 6.2 Sequencing with D8 (`d8-sg-role-split`)

Both specs edit `infra/modules/sync_pipeline` (D8: `ec2.tf`, `iam.tf`, `network_canary.tf` security group;
this spec: `lambda.tf` and `network_canary.tf` runtime line) and both use the receiver dry run. Mixing
them makes a DR failure ambiguous (SG, role or runtime?). Recommended order: the image and Apply B any
time (they do not touch the sync module); Apply C after D8's Step B and DR-2 have passed (or, if the owner
prefers Python first, D8 starts after Apply C's DR-3). Never one apply inside the other's dry-run window.
The two specs touch different lines of `network_canary.tf`; whichever lands second rebases and
re-plans.

## 7. Validation matrix (verify by evidence)

| Claim | Evidence (not an exit code) | Task |
|-------|-----------------------------|------|
| Suite is green on 3.14 | `pytest` output on `test_env314`: 737 passed, 3 skipped (plus new tests) | 2.2, 3.1 |
| Interpreter matches runtime | guard test passes on 3.14 venv; fails with the 3.12 venv after the strings change | 3.2 |
| Render deps resolve | `pip install --dry-run --report` per target, filenames quoted | 1.2, 5.1 |
| Image builds and imports | CodeBuild log: Python 3.14.x line, pinned versions, `pip check` clean | 6.3 |
| Render output unchanged within gates | compare report R0 vs production, R1 vs R0, PNGs viewed | 6.2, 6.4 |
| Render really ran | `render_entrypoint.sh complete`, products with fresh timestamps, `ProductsWritten` > 0 after upload for the replay id | 6.2, 6.4 |
| Lambdas on 3.14 | `get-function-configuration`, `runtime_info` log line | 7.3, 8.4 |
| Sync path still works | DR-3: real `receiver_arm` cold start from `stopped`, C1-C7 pass, canary `dtls_replay` pass | 8.4 |
| Real contact | gated observation: products and `ProductsWritten` of the first contact after the change | 9.1 |

**DR-3 deviation list (written to `docs/CONTACTS.md` BEFORE the run, rule 2026-11-23):** no real satellite
signal; contact id is a test id; DTLS leg exercised only by the canary replay (as DR-1/DR-2); runtime is the
only thing that differs from the last passed dry run, so a failure is attributable. Same principals
(EventBridge -> state machine -> `receiver_arm` role), same instance state (stopped), same network path.

## 8. Live-contact constraints (R8)

- The change set books, reserves or cancels nothing; `contact_scheduler` is never invoked (its cron is
  DISABLED and stays so).
- Freeze check before: Apply B, Apply C, the ECR anchor tag, the CodeBuild start and every replay that
  runs on Batch (a replay competes for the same queue and instance types as a real render).
- From the CodeBuild start until the keep-or-roll-back decision the live render tag is the candidate:
  the owner books nothing in that window (typically under a day). If a contact becomes imminent, the
  rollback is executed first.
- Apply C and DR-3 are never scheduled inside a booked contact window; the instance is `stopped` when the
  dry run starts and is left `stopped`.
- The first real contact after the change is observed (task 9.1) and its products compared with an
  expectation; this spec books nothing.

## 9. Rollback (R9)

| Layer | Trigger | Action | Cost / time |
|-------|---------|--------|-------------|
| Image | replay fails the gates, smoke fails, real render regresses | retag `py312-last-good` as `latest` (5.4) | seconds, no apply |
| Lambdas B/C | `runtime_info` missing, import error, DR-3 fails | revert the commit's `runtime` strings (keep or drop the log line), plan, agree, apply; for C the instance must be `stopped` | one apply per batch |
| Test venv | suite red on 3.14 | keep using `test_env` (3.12) | none |
| Anchor lost | more than 4 newer images pushed (F14) | rebuild the old image from the pre-change commit with the old Dockerfile (15 min) | a build |

Cutover criteria for rebuilding `test_env` on 3.14 and deleting the 3.12 venv: Apply C done, DR-3
passed, the first real contact after the change observed (or the owner waives it), image decision made.
Until then 3.12 remains available as `test_env`. `py -3.12` remains installed, so the old venv can be
recreated (`py -3.12 -m venv`, `pip install` from the old freeze kept in the task log).

## 10. Failure modes (error handling)

| Operation | Failure | Class | What happens | Logged |
|-----------|---------|-------|--------------|--------|
| `pip install --only-binary` in the image | no wheel for a pin | fatal | build fails at that step; no push; `latest` unchanged | CodeBuild log |
| `smoke_imports.py` | any import or check fails | fatal | non-zero exit with the failing item; no push | CodeBuild log |
| CodeBuild push | timeout / network | recoverable | `latest` unchanged (anchor still `latest`); retry counts against the 3-push budget | CodeBuild log |
| ECR `put-image` anchor | tag exists / access | recoverable | stop before the build; nothing changed | CLI output |
| Replay job | exits non-zero or logs a Python traceback | fatal for the candidate | no keep decision; roll back or fix; the replay prefix is deleted after review | Batch log group |
| Replay "success" with no products | `ProductsWritten` = 0 or prefix empty | fatal | treated as failure (verify-by-evidence) | CloudWatch |
| compare tool | prefix missing/empty | usage error | exit 2, message | stderr |
| compare tool | gate exceeded | review | exit 1 with report; owner decides | report JSON |
| Terraform apply (B/C) | provider/API rejects the runtime | fatal for that apply | nothing changes for the failing function (Lambda keeps the old runtime); stop and revert | apply output |
| Lambda init after the change | import error on 3.14 | recoverable | alarms (`lambda-errors`) fire on the next invocation; roll back by revert | CloudWatch |
| `receiver_arm` in DR-3 | any of C1-C7 fails | fatal for Apply C | rollback of C; the instance returns to `stopped` | state machine + logs |

Validation rules for the new CLI (`compare_render_products.py`): `--baseline` and `--candidate` required,
each either `s3://bucket/prefix/` or an existing directory; ids must match `^[A-Za-z0-9-]{1,80}$`; the
output path must not exist (no overwrite); gates are optional floats >= 0.

## 11. Open questions (owner decisions)

> **Owner decision 2026-12-16: all defaults accepted** (OQ-1 to OQ-13 as written below, each 'Default' or 'Proposed answer' column is the decision).

| Id | Question | Recommendation |
|----|----------|----------------|
| OQ-1 | Lambda also lists `python3.15` (same 2029-06-30 date, upstream released 2026-10-09; botocore 1.43.36 does not know it yet). Stay on 3.14 as decided? | Yes: 3.14 has a wheel ecosystem proven here today; revisit 3.15 in a later bump |
| OQ-2 | Order relative to D8: Apply C after D8's Step B + DR-2, or Python first? | D8 first; image and Apply B are independent |
| OQ-3 | Candidate straight to `latest` under a freeze (D-4), or a candidate tag plus a temporary job definition (2 extra applies)? | Straight to `latest`; it is the closest to live and the rollback is seconds |
| OQ-4 | Comparison gates (5.5) | Decide after the R0 noise floor is known |
| OQ-5 | The delegation rules do not name Dockerfiles or `requirements.txt`. Assign to `python` as for `*.tftpl`? | Yes, record it in `delegation-and-safety.md` |
| OQ-6 | Orchestrator end-to-end replay with an 8.6 GiB S3 copy (about 0.2 USD/month while it exists), or synthetic invocation plus next-contact evidence? | Do the copy |
| OQ-7 | `aggregation_trigger` has 0 invocations in 60 days: upgrade (D-12) or retire it in a separate spec? | Upgrade now, file the retirement as a follow-up |
| OQ-8 | The owner pushes the branch to GitHub for the viirs build (A4); confirm the branch name `feat/python-314-upgrade` | Confirm |
| OQ-9 | SDR image on Python 3.10 (upstream EOL 2026-10-01) with unpinned pips: open a follow-up spec? | Yes |
| OQ-10 | Exempt a `keep-` tag from the ECR keep-5 lifecycle (Terraform change in two modules) so a rollback anchor cannot expire? | Not now; respect the 3-push budget |
| OQ-11 | Remove apt `libgdal-dev gdal-bin libgeos-dev libproj-dev proj-data` (likely redundant with the wheels; not verified) | Later, as its own measured change |
| OQ-12 | Date to rebuild `test_env` on 3.14 and delete the 3.12 venv (section 9 criteria) | After the first real contact |
| OQ-13 | Python 3.10 in the SDR image is an assumption from Ubuntu 22.04; confirm by a read in task 1.2 | Confirm |

## 12. Tests and guards (R10)

Unit-testable: the guard test (5.2); the compare tool on synthetic data (5.5); the smoke script's
structure (it can run on the 3.14 venv: import list and the Agg/PROJ/CRS/HDF5 checks need cartopy, which
is in `tests/requirements.txt`); `runtime_info` per handler (`caplog`); the requirements pin format.
Integration only (AWS or image): the build, the replays, DR-3, the orchestrator replay, the first real
contact. Each new test is accompanied by a revert check in its task.

## 13. Documentation and learning (R11)

Stale "3.12" statements to fix or mark superseded: `.kiro/steering/aws-knowledge.md` (Python Test
Environment section and the AL2023 section's "dev box runs 3.12" wording),
`.kiro/skills/aws-ground-station/SKILL.md` lines 110 and 285, `articles/article-7-well-architected.md` row
66, `docs/LESSONS_SYNC_FIRST_CONTACTS.md` row 166, `docs/reviews/REPO_REVIEW_2026-11-19.md` (historical,
mark only), the handler docstrings, `infra/modules/viirs_visualization/main.tf:5`, `docs/CONTACTS.md`
(DR-3 entry), `docs/README.md` index. Not edited: the locked `sync-receiver-ddx` spec.

Learnings to backport (each symptom / incorrect / correct / why):

1. **`terraform validate` does not validate Lambda `runtime`** (aws 5.100.0 accepts `python3.99`): check
   the botocore `Runtime` enum and the guard test; target `terraform` skill / `terraform-aws` skill.
2. **ECR keep-last-5 with `tagStatus = any` expires a tagged rollback anchor**: budget pushes before a
   decision; target skill `rebuild-image-from-branch`.
3. **Test numerics must match the shipped image**: the venv ran numpy 2.5 while the image ran 1.26.4;
   pins file shared by venv and image; target `aws-knowledge.md` (replaces the "3.12" lesson text).
4. **On 3.14, running code cannot reproduce the 3.9 annotation crash (PEP 649)**: keep AST
   `feature_version` guards; target `aws-knowledge.md` AL2023 section.
5. **Wheel availability can be proven without installing**: `pip install --dry-run --report --platform
   ... --python-version 3.14`; target `aws-knowledge.md` or `terraform-aws` skill (build section).
6. **`contact_scheduler` books paid contacts when invoked**: never use it as a smoke test; target
   `aws-ground-station` skill.
7. **Render replays must use a distinct `CONTACT_ID` and the real `INPUT_PREFIX`**: isolation of products
   and metric; target `validate-a-pass` skill.

## 14. Risks and unknowns

| Id | Risk / unknown | Mitigation |
|----|----------------|------------|
| R-1 | numpy 1 to 2, scipy 1.13 to 1.18, matplotlib 3.9 to 3.11, Pillow 10 to 13, rasterio 1.3 to 1.5 change rendered output | R0/R1 replay + compare tool + human look; rollback by retag |
| R-2 | Runtime-provided boto3 on python3.14 unknown (F4) | `runtime_info`; Apply B before C; read-only APIs only in the changed handlers' tests |
| R-3 | Windows suite cannot run POSIX-only tests (SIGUSR1), and the 3.14 venv is Windows wheels | Image smoke on Linux wheels; DR-3 on the instance; the receiver is unchanged |
| R-4 | ECR lifecycle expires the anchor | 3-push budget; digest recorded in the spec; OQ-10 |
| R-5 | Wheel-bundled GDAL/PROJ vs apt `libgdal-dev`/`libproj-dev` in the same image | smoke checks (CRS, Transformer); OQ-11 for later |
| R-6 | Natural Earth download step (`cartopy.io.shapereader.natural_earth`) changed between cartopy 0.23 and 0.26 | the build runs it; a failure stops before the push |
| R-7 | 15-minute CodeBuild timeout | wheels only (faster); the build had margin before; rollback does not depend on a build |
| R-8 | `boto3` 1.34 to 1.45 changes default S3 integrity checksums inside the image | scripts use the AWS CLI for S3 transfers; the replay exercises the upload path |
| R-9 | Pins drift (versions move daily) | pins are a lock regenerated on purpose; the date is in the file header |
| R-10 | The orchestrator copy replay writes 8.6 GiB | cost noted (OQ-6), deleted after review |
| R-11 | Unknown: the Python patch version Lambda runs; Lambda may auto-apply runtime patches (runtime management is not set to Manual in `infra/`) | `runtime_info` records it; the replay-free handlers are stdlib + boto3 |
| R-12 | Unknown: the Ubuntu 22.04 Python version in the SDR image (assumed 3.10) | task 1.2 reads it |

## 15. Traceability

R1 -> 3, 5.7; R2 -> 5.3, 6; R3 -> 5.4; R4 -> 5.1, 5.2, 9; R5 -> 5.2, 5.7; R6 -> 6, 6.1, F11; R7 -> 5.5,
5.6, 7; R8 -> 8, 6.2; R9 -> 5.4, 9; R10 -> 5.2, 12; R11 -> 13. Tasks: see `tasks.md` (every task lists
its requirements).

## 16. Responses to a design review

(Empty until a review exists.)

## Sources

- AWS Lambda Python runtimes table, deprecation dates, disabled features, response format:
  https://docs.aws.amazon.com/lambda/latest/dg/lambda-python.html
- AWS Lambda runtimes (supported table, architectures, new runtime policy, runtime changes are the customer's):
  https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html
- Amazon Linux 2023 Python (system Python 3.9, side-by-side 3.11 to 3.15):
  https://docs.aws.amazon.com/linux/al2023/ug/python.html
- What's New in Python 3.14 (release date, PEP list, GC revert in 3.14.5):
  https://docs.python.org/3.14/whatsnew/3.14.html
- Python release cycle and EOL dates: https://endoflife.date/api/python.json
- Docker Hub tags for `library/python` (read via the Docker Hub API, 2026-12-16):
  https://hub.docker.com/v2/repositories/library/python/tags
- PyPI wheel resolution: `pip install --dry-run --report` against pypi.org (pip 26.1.2, Python 3.14.6),
  2026-12-16; wheel file names are quoted in design 2.3.
- Repo evidence: `docs/LESSONS_SYNC_FIRST_CONTACTS.md` (follow-up row), `.kiro/steering/aws-knowledge.md`
  (Python Test Environment), `.kiro/skills/rebuild-image-from-branch/SKILL.md`,
  `.kiro/skills/validate-a-pass/SKILL.md`, `scripts/viirs/render_entrypoint.sh`,
  `docker/viirs-visualization/Dockerfile`, `infra/modules/**/lambda*.tf`.
- Not verified from a primary source in this session: the Python version of Ubuntu 22.04's `python3`
  (OQ-13), that wheel-bundled GDAL/GEOS/PROJ make the apt libraries redundant (OQ-11), the boto3 version
  inside the python3.14 Lambda runtime (A1).
