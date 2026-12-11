variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
}

variable "environment" {
  description = "Deployment environment name"
  type        = string
}

variable "account_id" {
  description = "AWS account ID"
  type        = string
}

variable "satellite_norad_id" {
  description = "NORAD catalog ID for the target satellite (NOAA-20 = 43013)"
  type        = number
  default     = 43013
}

variable "satellite_id" {
  description = "AWS Ground Station satellite UUID (from aws groundstation list-satellites)"
  type        = string
}

variable "satellite_onboarded" {
  description = "Confirms the satellite has been onboarded into this AWS account (see modules/mission_profile)"
  type        = bool
  default     = false
}

variable "groundstation_role_arn" {
  description = "ARN of the IAM role for Ground Station service data delivery (from modules/security)"
  type        = string
}

variable "kms_key_arn" {
  description = "ARN of the shared KMS key (from modules/security)"
  type        = string
}

variable "kms_key_id" {
  description = "ID of the shared KMS key (from modules/security)"
  type        = string
}

variable "sns_topic_arn" {
  description = "ARN of the shared SNS topic for failure notifications (from modules/security)"
  type        = string
}

# ---------------------------------------------------------------------------
# Demod/Decode antenna configuration
# ---------------------------------------------------------------------------
# Defaults match modules/mission_profile's existing DigIF antenna_downlink_config
# (7812 MHz / 30 MHz / RHCP) and the validated JPSS-1 QPSK demod/decode JSON
# published in aws-samples/aws-groundstation-s3-data-delivery
# (cfn/jpss1-gs-to-s3.yml). See infra/modules/sync_pipeline/groundstation.tf for
# how these feed the DemodulationConfig / DecodeConfig unvalidatedJSON.

variable "center_frequency_mhz" {
  description = "Downlink center frequency in MHz"
  type        = number
  default     = 7812
}

variable "bandwidth_mhz" {
  description = "Downlink bandwidth in MHz"
  type        = number
  default     = 30
}

variable "symbol_rate_msps" {
  description = "QPSK symbol rate in Msps"
  type        = number
  default     = 15
}

# ---------------------------------------------------------------------------
# Receiver EC2 / networking
# ---------------------------------------------------------------------------

variable "receiver_ami_id" {
  description = <<-EOT
    Pinned AMI id of the AWS Ground Station Dataflow Endpoint Application (DDX) image
    (groundstation-al2023-ddx2.6.2-ami-*, owner 575398917104). Pinned on purpose: no
    most_recent lookup, so an AWS image release never replaces the receiver by surprise.
    ec2.tf checks owner and name prefix at plan time.
  EOT
  type        = string

  validation {
    condition     = can(regex("^ami-[0-9a-f]{8,17}$", var.receiver_ami_id))
    error_message = "receiver_ami_id must look like ami-0123456789abcdef0 (ami- followed by 8 to 17 lowercase hex digits)."
  }
}

variable "receiver_wan_port" {
  description = "UDP port the DDX listens on (DTLS) on the dataflow ENI: the Ground Station endpoint port. Must differ from receiver_lan_port (ec2.tf checks it at plan time)."
  type        = number
  default     = 55888

  validation {
    condition     = var.receiver_wan_port >= 1 && var.receiver_wan_port <= 65535 && floor(var.receiver_wan_port) == var.receiver_wan_port
    error_message = "receiver_wan_port must be an integer from 1 to 65535."
  }
}

variable "receiver_lan_port" {
  description = "UDP port on the loopback where the DDX delivers decrypted datagrams and the listener service reads them. Must differ from receiver_wan_port (ec2.tf checks it at plan time)."
  type        = number
  default     = 50000

  validation {
    condition     = var.receiver_lan_port >= 1 && var.receiver_lan_port <= 65535 && floor(var.receiver_lan_port) == var.receiver_lan_port
    error_message = "receiver_lan_port must be an integer from 1 to 65535."
  }
}

variable "receiver_dataflow_device" {
  description = "Network device name of the dataflow ENI inside the receiver (the second NIC of the AMI is eth1). Written to the DDX stream configuration."
  type        = string
  default     = "eth1"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{0,14}$", var.receiver_dataflow_device))
    error_message = "receiver_dataflow_device must be a Linux interface name such as eth1 (lowercase letters and digits, at most 15 characters)."
  }
}

variable "ddx_max_wan_rate_bps" {
  description = "maximumWanRate of the DDX stream in bits per second (AWS template value 4000000000)."
  type        = number
  default     = 4000000000

  validation {
    condition     = var.ddx_max_wan_rate_bps > 0 && floor(var.ddx_max_wan_rate_bps) == var.ddx_max_wan_rate_bps
    error_message = "ddx_max_wan_rate_bps must be a positive integer."
  }
}

variable "receiver_verify_timeout_seconds" {
  description = "Time the receiver_arm Lambda keeps retrying the health script after the instance is reachable over SSM, in seconds."
  type        = number
  default     = 120

  validation {
    condition     = var.receiver_verify_timeout_seconds >= 30 && var.receiver_verify_timeout_seconds <= 300 && floor(var.receiver_verify_timeout_seconds) == var.receiver_verify_timeout_seconds
    error_message = "receiver_verify_timeout_seconds must be an integer from 30 to 300 (the Lambda timeout and the pre-pass lead time are sized against it)."
  }
}

variable "receiver_instance_type" {
  description = "EC2 instance type for the synchronous receiver (the DDX needs at least 4 vCPUs; allow-list, user decision 2026-11-27)"
  type        = string
  default     = "c6i.xlarge"

  validation {
    condition     = contains(["c6i.xlarge", "c6i.2xlarge", "c6i.4xlarge", "c5.xlarge", "m6i.xlarge"], var.receiver_instance_type)
    error_message = "receiver_instance_type must be one of c6i.xlarge, c6i.2xlarge, c6i.4xlarge, c5.xlarge, m6i.xlarge (all 4 vCPUs or more)."
  }
}

variable "receiver_root_volume_gb" {
  description = "Root EBS volume size in GB for the receiver instance"
  type        = number
  default     = 100
}

variable "contact_min_duration_seconds" {
  description = "Minimum viable contact duration in seconds"
  type        = number
  default     = 300
}

variable "contact_pre_pass_duration_seconds" {
  description = <<-EOT
    Lead time before AOS, in seconds. Longer than the existing async profile's
    120s -- the receiver EC2 must be running with the DDX and the listener
    service up before Ground Station starts streaming, with no S3 buffer to
    fall back on if it isn't ready in time.

    600s covers the receiver_arm Lambda's worst-case budget (540 s timeout):
    up to 240s waiting for EC2 to reach running state, plus up to 120s waiting
    for the SSM agent to register Online, plus the readiness verify loop
    (receiver_verify_timeout_seconds), see lambdas/receiver_arm/handler.py.
  EOT
  type        = number
  default     = 600
}

variable "tags" {
  description = "Tags to apply to resources"
  type        = map(string)
  default     = {}
}

# -- Shared Batch aggregation chain -------------------------------------------
# Architecture principle: sync and async converge at the first common artifact
# (the frame capture in S3) and share everything after it. The aggregation is
# therefore ALWAYS the shared Batch job (modules/batch_compute); there is no
# CodeBuild fallback. use_batch_aggregation is kept as an explicit guard so a
# misconfigured root module fails at plan time with a clear message instead of
# silently producing a state machine with empty queue/job-definition ARNs.

variable "use_batch_aggregation" {
  description = "Must be true: the sync pipeline's aggregation is the shared Batch job (no CodeBuild fallback). The root module wires this from enable_batch_compute, so enable_sync_pipeline requires enable_batch_compute = true."
  type        = bool

  validation {
    condition     = var.use_batch_aggregation
    error_message = "The sync pipeline requires the shared Batch aggregation chain: set enable_batch_compute = true when enable_sync_pipeline = true (the sync CodeBuild fallback was retired)."
  }
}

variable "batch_aggregation_job_queue_arn" {
  description = "ARN of the shared Batch aggregation job queue (groundstation-noaa20-agg-queue). Required."
  type        = string

  validation {
    condition     = length(var.batch_aggregation_job_queue_arn) > 0
    error_message = "batch_aggregation_job_queue_arn must be set: the sync pipeline requires the shared Batch aggregation chain (enable_batch_compute = true)."
  }
}

variable "batch_aggregation_job_definition_arn" {
  description = "ARN of the shared Batch aggregation job definition (groundstation-noaa20-aggregation, unversioned). Required."
  type        = string

  validation {
    condition     = length(var.batch_aggregation_job_definition_arn) > 0
    error_message = "batch_aggregation_job_definition_arn must be set: the sync pipeline requires the shared Batch aggregation chain (enable_batch_compute = true)."
  }
}

variable "assets_bucket_name" {
  description = "Name of the SDR output bucket, which holds software/ (CSPP J01 LUT tarball) and lut-cache/. Passed to the shared aggregation job as ASSETS_BUCKET; the sync bucket has neither prefix."
  type        = string

  validation {
    condition     = length(var.assets_bucket_name) > 0
    error_message = "assets_bucket_name must be set: the shared aggregation job reads the CSPP LUT assets from the SDR output bucket, so enable_sync_pipeline requires enable_sdr_pipeline = true."
  }
}

variable "enable_network_canary" {
  description = "Create the TEMPORARY network canary Lambda (in the receiver subnet with the receiver SG) that sends test UDP datagrams to the receiver ENI"
  type        = bool
  default     = false
}
