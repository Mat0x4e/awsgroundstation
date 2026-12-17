# variables.tf - inputs for the Polar2Grid side-by-side trial module.
# Gated by enable_polar2grid_trial in the root (default false).

variable "project_name" {
  description = "Project name used for resource naming and tagging (e.g. groundstation-noaa20)"
  type        = string
}

variable "account_id" {
  description = "AWS account ID - used to scope IAM trust policies"
  type        = string
}

variable "kms_key_arn" {
  description = "ARN of the KMS CMK used for S3 SSE-KMS, ECR and CloudWatch Logs encryption"
  type        = string
}

variable "data_bucket_name" {
  description = "Name of the S3 bucket holding the SDR/GEO input (contacts/*) and receiving products-p2g/* (the sync output bucket)"
  type        = string
}

variable "data_bucket_arn" {
  description = "ARN of the data bucket. Job role: read contacts/*, write products-p2g/* only (never products/)."
  type        = string
}

variable "github_repo_url" {
  description = "GitHub repository the image build clones (native CodeBuild GitHub source, same repo as the viirs image build)"
  type        = string
  default     = "https://github.com/Mat0x4e/awsgroundstation.git"
}

variable "source_version" {
  description = "Git ref the image build checks out. docker/polar2grid/Dockerfile must exist on this ref; override at start-build (--source-version) while the branch is not merged to main."
  type        = string
  default     = "main"
}

variable "cmgdem_sha256" {
  description = "Full sha256 of CMGDEM.hdf, passed to docker build as CMGDEM_SHA256. The Dockerfile build FAILS when empty; it can also be supplied per build with start-build --environment-variables-override."
  type        = string
  default     = ""
}

variable "default_products" {
  description = "Default P2G_PRODUCTS baked into the job definition (space-separated Polar2Grid product ids); overridable per job"
  type        = string
  default     = "night_microphysics night_fog adaptive_dnb m15 i05"
}

variable "tags" {
  description = "Common tags applied to all resources in this module"
  type        = map(string)
  default     = {}
}
