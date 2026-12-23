# Polar2Grid side-by-side trial

Branch `feat/p2g-side-by-side`. Contact B: `b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3`, date 2026/12/18.

---

## 1. Purpose and scope

The nasa-branch VIIRS renderer (`visualize_nasa.py`) produces daytime true colour, false colour
(I-band), and thermal imagery. It has no night products. Contact #10 (2026-12-13) showed that
five defects exist in the custom render layer: GeoTIFF OOM at high latitudes, unmasked fill codes,
granule-gap smearing, incorrect SZA normalisation, and an imprecise swath extent. Polar2Grid 3.3,
the CSPP-sanctioned processing tool, handles all five of these cases differently and also carries
night-specific composites (Night Microphysics, night fog, DNB) that the nasa branch does not.

This trial runs Polar2Grid as a **parallel render branch** alongside the existing nasa branch,
against contact B, which was booked specifically for night data. The goal is:

- Verify that night composites are producible at the job memory limit (30720 MiB) on a full pass.
- Measure wall time and actual peak memory on the contact-B swath.
- Inspect Night Microphysics and night fog content on a pass that has genuine darkness.
- Compare thermal output (M15) between the two branches for geolocation and stretch consistency.

The trial does **not** replace the nasa branch and does **not** change the state machine, the
visualization Lambda, or any existing job definition. It is an addition only.

---

## 2. Design

### 2.1 Architecture fit

The project's converge-early principle (`docs/ARCHITECTURE.md`) requires that both downlink paths
(async DigIF, sync demod/decode) share one aggregation job, one image, one job definition, and
one visualization pipeline after the first common artifact (CCSDS frames in S3). The nasa and
satdump branches already satisfy this by using the same job definition with a `RENDER_BRANCH`
switch. Adding a `p2g` branch follows the same pattern.

However, Polar2Grid requires a significantly different set of Python libraries (conda-forge,
satpy, pyresample, GDAL) and bakes in a 124 MB auxiliary file (`CMGDEM.hdf`). Putting it in the
existing viirs-visualization image would add roughly 1.4-1.5 GB and mix a Python 3.14 conda
environment with the Python 3.12 pip environment. A separate image is the correct choice for the
trial. It avoids bloating the existing image and isolates the GPL-licensed stack. If a decision is
taken to adopt Polar2Grid permanently, the two images can be re-evaluated at that point.

### 2.2 Render script

`scripts/viirs/p2g_render.sh` is the render entrypoint baked into the p2g image at
`/opt/scripts/viirs/p2g_render.sh`. It follows the same env-var contract as `render_entrypoint.sh`
(INPUT_BUCKET, INPUT_PREFIX, CONTACT_ID, CONTACT_DATE, KMS_KEY_ID, ENABLE_GEOTIFF) and uses the
same `products-p2g/` output prefix convention.

Default products: `night_fog adaptive_dnb m15`. `night_microphysics` and `i05` were dropped (see
"Product choices" below).

The script:
1. Syncs the widened SDR/GEO set from S3 (adds SVM07, SVM11, SVM12, SVM16, SVDNB, GDNBO vs
   the nasa branch include list).
2. Runs `polar2grid -v -r viirs_sdr -w geotiff -p <products> -f <dir>` (CLI invocation only;
   see GPL rule below). `-v` sends polar2grid/satpy warnings to CloudWatch. The step is wrapped in
   `/usr/bin/time -v` when present, and the script logs peak memory afterwards from cgroup v2
   `memory.peak` (container total, includes page cache) and from the max RSS of the largest
   process. Both sources worked in Batch on EC2 (section 8); the log says "not available" for any source that is missing.
3. Drops zero-byte `.tif` files left by a killed run before counting outputs.
4. Converts each GeoTIFF to PNG with `gdal_translate`; retains GeoTIFF if ENABLE_GEOTIFF=true.
5. Uploads to `products-p2g/` and emits `ProductsWritten` to CloudWatch AFTER the upload
   (dispatch-vs-completion rule). The metric call uses `ContactId=<id>` (since PR #48), the same series
   per contact as the production render. The alarm `viirs-products-written-zero` takes the MIN over all
   `ContactId` series, so a trial that writes 0 products fires it, and a trial that succeeds does not hide a
   production zero.
6. Fails loudly: exits non-zero if no non-empty file is produced for any requested product;
   also emits `VisualizationFailed` on any non-zero exit (via EXIT trap).
7. Rejects bad products without uploading them (the other products are still uploaded):
   - Degenerate (exit 6): a 5% decimated XYZ dump is read per band (`gdal_translate -b N`, because
     the XYZ driver writes band 1 only); over valid pixels (alpha != 0) every non-alpha channel must
     have more than one distinct value.
   - Granule mismatch (exit 8): SDR_GRANULES = distinct `_dYYYYMMDD_tHHMMSSS_` keys over all
     `SV*.h5` files. For each product the granules having every file family it reads (night_fog:
     SVM12, SVM15, SVM16 + GMTCO or GMODO) must equal SDR_GRANULES. Derived from the input files
     because satpy does not report the granules it used; a granule with an SDR file but no
     matching GEO file would otherwise silently shrink the product.
   The checks are unit-tested with stub binaries (`tests/test_p2g_render.py`) and were run for real
   on contact #11 (section 8). The first real run exposed a false positive on multi-band output,
   fixed in 032bb2d.

#### Product choices

- **night_microphysics dropped.** In satpy 0.60.0 and polar2grid 3.3.0 the VIIRS recipe is
  `DNB, M12, M15` and no VIIRS enhancement exists, so the generic BT-difference stretch
  (R -4..2, G 0..10, B 243..293 K) is applied to a DNB radiance and an M12 temperature. Result on
  contact #11: R constant 170, G constant 255. Known upstream bug pytroll/satpy#1660 (open on
  2026-12-18). `night_fog` already uses the EUMETSAT-style prerequisites (M16-M15, M15-M12, M15)
  with a working stretch, and `adaptive_dnb` carries the DNB content. Evidence:
  `.agents/tasks/p2g-improve/diagnosis.md`. A user composite via `--extra-config-path` could fix
  it; it was not tried [unverified], so it is not shipped.
- **m15 kept, i05 dropped (project choice).** I05 is the 375 m imagery thermal band.
  M15 (10.76 um) is the 750 m narrow band used for quantitative brightness temperature, and
  with M16 for split-window products (the basis of `night_fog`). Polar2Grid's default
  `wgs84_fit` grid (~0.0057 deg, about 630 m) discards I05's extra resolution: measured
  r = 0.998 between m15 and i05 on contact #11 (`.agents/tasks/p2g-night/report.md`,
  section 4). We keep m15 as the thermal cross-check against the nasa branch. If 375 m detail is
  wanted later, run i05 on a finer grid (`--grid-coverage` / a user grid), not the default.
  Sources: M15 centre 10.76 um and M16 12.01 um from satpy 0.60.0 viirs_sdr.yaml; the I-band /
  M-band roles are the standard VIIRS band specification, not re-fetched for this change [unverified].

The script is shaped to drop into `render_entrypoint.sh` as a third branch value. See
section 4 for how that migration would work.

### 2.3 Terraform resources added (branch `feat/p2g-side-by-side`)

All resources live in `infra/modules/polar2grid_trial/` and are gated on
`enable_polar2grid_trial && enable_sync_pipeline`. Plan: 11 to add, 0 to change, 0 to destroy.

| Resource | Purpose |
|---|---|
| `aws_ecr_repository.polar2grid` | Private ECR repo for the p2g image (KMS, scan on push, keep last 3) |
| `aws_ecr_lifecycle_policy.polar2grid` | Lifecycle policy for the ECR repo |
| `aws_cloudwatch_log_group.p2g` | Log group `/aws/batch/groundstation-noaa20-p2g` |
| `aws_codebuild_project.p2g_docker_build` | Builds and pushes `docker/polar2grid/Dockerfile` |
| `aws_batch_job_definition.p2g` | New job definition (see section 3a) |
| `aws_iam_role.job` + policy | Job role scoped to `products-p2g/*` (see section 3b) |
| `aws_iam_role.execution` + policy | Execution role for the new ECR repo only |
| `aws_iam_role.codebuild` + policy | CodeBuild service role for ECR push and build logs |

No new Batch queue, no new compute environment. The job submits to the existing
`groundstation-noaa20-agg-queue`.

---

## 3. Open points resolved

### 3a. Job definition: new vs reuse

The existing render job definition (`groundstation-noaa20-render`) cannot be reused. The image
is part of the job definition, and Batch `SubmitJob` container overrides accept command,
environment, and resources but NOT the image. A separate image requires a separate job definition.

The new job definition `groundstation-noaa20-p2g`:
- Image: the private ECR repo for the p2g image (`:latest`).
- Compute: 8 vCPU / 30720 MiB (same as the render job; targets m6i.2xlarge instances).
- Command: `/bin/bash /opt/scripts/viirs/p2g_render.sh`.
- 1 attempt, 7200 s timeout.
- Default environment: `INPUT_BUCKET` = sync bucket, `KMS_KEY_ID`, `ENABLE_GEOTIFF=true`,
  `P2G_PRODUCTS` = `night_microphysics night_fog adaptive_dnb m15 i05` (the Terraform variable
  `default_products` still carries this old value; this task made no Terraform change, so override
  `P2G_PRODUCTS=night_fog adaptive_dnb m15` at submit time until the variable is updated).
- Per-contact overrides at submit time: `INPUT_PREFIX`, `CONTACT_ID`, `CONTACT_DATE`.
- Queue: `groundstation-noaa20-agg-queue` (existing; no new queue added).

### 3b. IAM roles

The job does not reuse the existing render roles for two reasons: the existing render job role
can write to `products/*`, which the trial must never touch; and the existing execution roles
are scoped to other ECR repos and log groups.

Three new roles:

**Job role** (`groundstation-noaa20-p2g-job`):
- S3 `GetObject` on `contacts/*` of the sync bucket (input).
- S3 `PutObject` and `GetObject` on `products-p2g/*` of the sync bucket (output). No `DeleteObject`.
- `ListBucket` limited to those two prefixes via `s3:prefix` condition.
- KMS `Encrypt`, `Decrypt`, `GenerateDataKey` on the project key.
- Logs `CreateLogGroup`, `CreateLogStream`, `PutLogEvents` on its own log group ARN only.
- `PutMetricData` on `Resource "*"` with `StringEquals cloudwatch:namespace = SDRPipeline`
  condition (the CloudWatch namespace API does not support resource-level scoping).
- No access to `products/*` -- this is the hard isolation boundary.

**Execution role** (`groundstation-noaa20-p2g-execution`):
- ECR pull on the new repo only.
- `ecr:GetAuthorizationToken` on `Resource "*"` (registry-level, cannot be scoped to a repo).
- Logs `CreateLogStream`, `PutLogEvents` on its own log group ARN only.

**CodeBuild service role** (`groundstation-noaa20-p2g-codebuild-service`):
- ECR push and pull on the new repo.
- Logs write on its own build log group.
- KMS access on the project key.
- No S3 access.

IAM review (Checkov run): no unconditioned wildcards; no HIGH or CRITICAL findings. Two advisory
findings documented in `infra/modules/polar2grid_trial/codebuild.tf` and `main.tf`:
- CKV_AWS_316 (privileged CodeBuild) -- required for Docker builds, skipped with reason comment.
- CKV_AWS_51 (ECR tag mutability) -- job definition pulls `:latest`, so immutable tags would
  break the rebuild-and-push flow, skipped with reason comment.

---

## 4. Future: RENDER_BRANCH=p2g in render_entrypoint.sh

The current trial uses a standalone job definition with its own entrypoint script
(`p2g_render.sh`). `render_entrypoint.sh` has a `case "$RENDER_BRANCH"` switch that currently
accepts `satdump|nasa`. Adding `p2g` as a third value is the natural next step if the trial
succeeds and a decision is made to operate Polar2Grid alongside the nasa branch on a recurring
basis.

What the migration would require:
1. Add `p2g)` as a third case in `render_entrypoint.sh`, sourcing or inlining the logic from
   `p2g_render.sh`. The env-var contract is already identical, so no Lambda changes are needed.
2. Decide whether to merge the p2g image into the existing viirs-visualization image (adds ~1.5
   GB; avoids a separate job definition) or keep them separate (simpler isolation; two job
   definitions stay in sync). The separate-image approach is recommended for the trial period.
3. If merged: update the viirs-visualization Dockerfile to install the conda env, bake in
   `CMGDEM.hdf`, and set `SATPY_DATA_DIR`. Rebuild via `groundstation-noaa20-viirs-docker-build`
   with `--source-version <branch>` (native GitHub source; `--source-version` is correct here,
   not `REPO_BRANCH`).
4. If kept separate: the visualization Lambda would need a second `RENDER_BRANCH` path that
   points to the p2g job definition instead of the render job definition. The state machine would
   also need a second render step or a fan-out if both branches are to run in parallel.

For the trial, none of the above is needed: the p2g job is submitted manually.

---

## 5. GPL compliance rule

Polar2Grid 3.3 and its dependency satpy are licensed under GPL-3.0. pyresample is LGPL-3.0.
The obligations relevant to this trial:

**How we invoke Polar2Grid:** `p2g_render.sh` calls `polar2grid ...` as a separate command-line
process. Our own Python scripts (`sdr_reader.py`, `visualize_nasa.py`, etc.) do NOT import
`polar2grid` or `satpy`. The command-line boundary is the structural separation that keeps our
scripts from becoming a combined work under GPLv3.

**The image stays in this account's private ECR.** The ECR repo is private, lives in account
`471112743408`, and is tagged as internal-use-only. If the image is never distributed outside
this AWS account (not pushed to Docker Hub, not shared with a customer, not published), the GPL
conveying obligations are not triggered. This constraint is documented in a comment in
`infra/modules/polar2grid_trial/main.tf`.

**Rules to maintain compliance:**
- Never import `satpy` or `polar2grid` from our Python scripts. Only call the CLI.
- Never push the p2g image to a public registry or share it outside account `471112743408`.
- If external distribution is ever considered, obtain counsel review before proceeding.
- The rule applies to all branches derived from `feat/p2g-side-by-side` and to any image built
  from `docker/polar2grid/Dockerfile`.

---

## 6. S3 prefix

The p2g trial writes outputs to a separate prefix to prevent any possibility of overwriting the
nasa/satdump products.

| Path | Contents |
|---|---|
| `s3://groundstation-noaa20-sync-output-471112743408/products-p2g/<CONTACT_DATE>/<CONTACT_ID>/` | p2g GeoTIFF and PNG outputs for this trial |
| `s3://groundstation-noaa20-sync-output-471112743408/products/<CONTACT_DATE>/<CONTACT_ID>/` | Existing nasa/satdump render outputs (untouched) |

The job role for `groundstation-noaa20-p2g` has `PutObject`/`GetObject` on `products-p2g/*` and
no permissions on `products/*`. The IAM boundary enforces the prefix separation at the S3 API
level, not just by convention.

For contact B, the full output path is:
`s3://groundstation-noaa20-sync-output-471112743408/products-p2g/2026/12/18/b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3/`

---

## 7. Terraform plan summary (for reference)

**Applied 2026-12-17** after the owner's agreement ("Apply"): 11 added, 0 changed, 0 destroyed;
re-plan No changes; plan file deleted. Job definition `groundstation-noaa20-p2g:1`, build project
`groundstation-noaa20-p2g-docker-build`, repository `groundstation-noaa20-polar2grid`.

**CMGDEM.hdf hash (verified 2026-12-17):**
`f33f1f867d79fff4fafe128f61c154236dd74fcc97bf418ea1437977a38d0604`, computed from a fresh download of
`https://bin.ssec.wisc.edu/pub/CSPP/p2g/data/CMGDEM.hdf` and identical to the `known_hash` pinned in
satpy `main` (`satpy/etc/composites/viirs.yaml`, modifiers `rayleigh_corrected_crefl` and
`rayleigh_corrected_crefl_iband`). Passed at build time as `CMGDEM_SHA256`; a permanent pin in
`terraform.tfvars` (`polar2grid_cmgdem_sha256`) is a follow-up with its own plan.
Validation results: `terraform validate` passed; `terraform fmt -check -recursive` clean;
`pytest tests/test_terraform_ascii.py` 13 passed; Checkov 46 passed, 2 advisory skipped (see 3b).

| Resource address | Action |
|---|---|
| `module.polar2grid_trial[0].aws_ecr_repository.polar2grid` | create |
| `module.polar2grid_trial[0].aws_ecr_lifecycle_policy.polar2grid` | create |
| `module.polar2grid_trial[0].aws_cloudwatch_log_group.p2g` | create |
| `module.polar2grid_trial[0].aws_codebuild_project.p2g_docker_build` | create |
| `module.polar2grid_trial[0].aws_batch_job_definition.p2g` | create |
| `module.polar2grid_trial[0].aws_iam_role.job` | create |
| `module.polar2grid_trial[0].aws_iam_role.execution` | create |
| `module.polar2grid_trial[0].aws_iam_role.codebuild` | create |
| `module.polar2grid_trial[0].aws_iam_role_policy.job` | create |
| `module.polar2grid_trial[0].aws_iam_role_policy.execution` | create |
| `module.polar2grid_trial[0].aws_iam_role_policy.codebuild` | create |

---

## 8. Contact B results

Run on contact #11 (`b02cfe5a-8ae0-4982-8059-e5ea5a70b8d3`, 2026/12/18), account 471112743408,
eu-central-1, queue `groundstation-noaa20-agg-queue`, job definition `groundstation-noaa20-p2g`
revision 1. Evidence: `.agents/tasks/p2g-improve/run-evidence.md`.

### 8.1 Runs

| Job | Image | Products | Result |
|---|---|---|---|
| `p2g-c11-step4` (524e91a4) | first build | night_microphysics night_fog adaptive_dnb m15 i05 (job-definition default) | FAILED, exit 6. adaptive_dnb, m15, i05 uploaded (6 files). night_microphysics and night_fog rejected as degenerate. |
| `p2g-c11-step4b` (cfcaf98d) | build c15336e8, source 032bb2d | adaptive_dnb night_fog m15 (overridden) | SUCCEEDED. 6 fresh objects, `ProductsWritten` count=6. |

Step4b's product list was overridden at submit because the job definition (Terraform, revision 1)
defaulted to the old five products. The default is now "adaptive_dnb night_fog m15"
(night_microphysics dropped until further notice by the owner 2026-12-18; i05 dropped, see section 8).

### 8.2 night_microphysics: dropped until further notice (owner, 2026-12-18)

The VIIRS composite is `DNB, M12, M15` with the generic BT-difference stretch (satpy#1660). Output
is degenerate: R constant 170, G constant 255. In step4 the gate reported 3 distinct values on
channel 1 (R). The cause is consistent with the run but not confirmed by it: the log has no
satpy composite lines (only the `polar2grid -v` command line), so the "DNB, M12, M15" prerequisite
check is unconfirmed by log. The diagnosis rests on the satpy 0.60.0 and polar2grid 3.3.0 wheels
(section 2.2, `.agents/tasks/p2g-improve/diagnosis.md`).

### 8.3 Default product list

Script default: `night_fog adaptive_dnb m15`. Deployed job definition default is still
`night_microphysics night_fog adaptive_dnb m15 i05` until a Terraform change lands; override
`P2G_PRODUCTS` at submit meanwhile. Stale objects from the 08:22 run (night_microphysics, night_fog)
and the 10:29 run (i05) remain under `products-p2g/2026/12/18/<contact>/`; none was deleted.

### 8.4 Peak memory (job limit 30720 MiB)

| Run | Products | cgroup `memory.peak` (incl. page cache, upper bound) | Max RSS, largest process (`/usr/bin/time -v`) |
|---|---|---|---|
| step4 | 5 | 27019 MiB | 21020 MiB |
| step4b | 3 | 23858 MiB | 17855 MiB |

Both sources work in Batch on EC2. Size memory from the RSS figure. The five-product run left about
3.7 GiB of headroom on the cgroup figure, so do not add products without raising the limit.

### 8.5 Granule rule and checks

9 SDR granules in the input set. `granule check ok` (9 of 9) for night_fog, adaptive_dnb, m15 and
i05. night_microphysics was skipped (unknown file families), moot after the drop. The rule counts
input files per granule, not granules satpy used (proxy, see section 2.2).

### 8.6 Degenerate-output gate

First run: false positive. `gdal_translate -of XYZ` writes band 1 only, so every RGB product showed
"1 distinct value" on channels 2 and 3 and night_fog was rejected, although the file is good
(independent rasterio read of the earlier night_fog TIFF: R 230, G 250, B 237 distinct values).
Fixed in 032bb2d (one dump per band, `-b N`) with tests that mimic the XYZ driver. Second run:

| Product | Channel distinct values | Valid decimated pixels |
|---|---|---|
| adaptive_dnb | 256 | 242438 |
| night_fog | 231 / 250 / 237 | 210543 |
| m15 | 129 | 210543 |

### 8.7 Outputs

Fresh in step4b (GeoTIFF + PNG): adaptive_dnb, m15, night_fog (PNG 69.6 MB, TIF 171 MB).
Side-by-side comparison against the nasa branch follows `docs/OPERATOR_RUNBOOK.md` step 4 and is
not part of this update.
