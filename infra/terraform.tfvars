# Stage 1: Deploy foundation (no Ground Station access required)
# Deployment region: eu-central-1 (Frankfurt)
# Ground station contacts are scheduled cross-region via Ohio 1, Oregon 1, or Stockholm 1.
# NOAA-20 (NORAD 43013) available stations: Cape Town 1, Hawaii 1, Ohio 1, Oregon 1, Stockholm 1
# Ireland 1 does NOT support NOAA-20 — confirmed 2026-06-18.
region                     = "eu-central-1"
environment                = "demo"
project_name               = "groundstation-noaa20"
ground_station_enabled     = true
satellite_onboarded        = true # NOAA-20 (NORAD 43013) confirmed onboarded 2026-06-19
enable_processing_pipeline = false
enable_sdr_pipeline        = true
enable_sync_pipeline       = true
enable_network_canary      = true # TEMPORARY: UDP path canary Lambda, remove after validation
# clean-compute-pipeline: Batch migration is deployed (Stages 1-2). Must stay true -- the SFN Map and async aggregation are Batch-only. See docs/CLEAN_COMPUTE_PIPELINE_HANDOFF.md.
enable_batch_compute = true
aws_profile          = "AWSAdminAccess-471112743408"
satellite_id         = "33f035e1-73f7-47a5-9df8-fbc48636dca8" # NOAA-20 UUID from list-satellites

# Polar2Grid side-by-side trial (private ECR + image build + Batch job definition, products-p2g/).
enable_polar2grid_trial = true
# CMGDEM.hdf pin: fresh download sha256 equals satpy main known_hash (satpy/etc/composites/viirs.yaml).
polar2grid_cmgdem_sha256 = "f33f1f867d79fff4fafe128f61c154236dd74fcc97bf418ea1437977a38d0604"

# Default tags
objective     = "demonstrator"
owner         = "mathieu.bonnet@soprasteria.com"
creation_date = "2025-05-22"
