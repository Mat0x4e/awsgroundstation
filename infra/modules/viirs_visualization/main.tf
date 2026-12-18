# main.tf — Lambda orchestrator function and CloudWatch log groups
#
# Resources:
#   - data.archive_file.viirs_orchestrator     — packages Lambda source into a zip
#   - aws_lambda_function.viirs_orchestrator   — orchestrator (Python 3.12, 512 MB, 60s)
#   - aws_cloudwatch_log_group.lambda          — /aws/lambda/…, 90-day retention, KMS
#   - aws_cloudwatch_log_group.codebuild       — /aws/codebuild/…, 90-day retention, KMS
#
# Satisfies: Requirements 11.3, 11.5

# ─────────────────────────────────────────────
# Lambda deployment package
# ─────────────────────────────────────────────

data "archive_file" "viirs_orchestrator" {
  type        = "zip"
  source_dir  = "${path.module}/../../../lambdas/viirs_visualizer"
  output_path = "${path.module}/../../../.build/viirs_orchestrator.zip"

  # Fixed mode and no bytecode keep the zip hash stable across runners.
  output_file_mode = "0644"
  excludes         = ["__pycache__", "__pycache__/*"]
}

# ─────────────────────────────────────────────
# Lambda function
# ─────────────────────────────────────────────

resource "aws_lambda_function" "viirs_orchestrator" {
  # checkov:skip=CKV_AWS_116: error alarms exist and triggers are low volume; no replay store needed.
  # checkov:skip=CKV_AWS_117: a VPC would need NAT or about 6 VPC endpoints (recurring cost, cold start); the function only calls AWS APIs.
  # checkov:skip=CKV_AWS_272: single-owner repo, deployed by Terraform from reviewed PRs; code signing not warranted.
  # checkov:skip=CKV_AWS_115: low-volume function with a single trigger; reserved concurrency would shrink the account pool and a throttle could drop a contact trigger.
  # checkov:skip=CKV_AWS_50: X-Ray tracing not needed; CloudWatch Logs and metrics give sufficient observability, consistent with the Step Functions skip.
  function_name = "${var.project_name}-viirs-orchestrator"
  description   = "VIIRS visualization orchestrator - detects path and submits CodeBuild job"

  filename         = data.archive_file.viirs_orchestrator.output_path
  source_code_hash = data.archive_file.viirs_orchestrator.output_base64sha256

  runtime = "python3.12"
  handler = "handler.lambda_handler"

  memory_size = 512
  timeout     = 60

  role = aws_iam_role.lambda_execution.arn

  environment {
    variables = {
      INPUT_BUCKET         = var.sdr_output_bucket_name
      CODEBUILD_PROJECT    = aws_codebuild_project.viirs_visualization.name
      ENABLE_GEOTIFF       = tostring(var.enable_geotiff)
      RENDER_COMPUTE       = var.render_compute
      ENABLE_DESTRIPE      = tostring(var.enable_destripe)
      KMS_KEY_ID           = var.kms_key_id
      BATCH_JOB_QUEUE      = var.batch_render_job_queue_arn
      BATCH_JOB_DEFINITION = var.batch_render_job_definition_arn
    }
  }

  # Encrypt the deployment package at rest with the project KMS CMK.
  kms_key_arn = var.kms_key_arn

  depends_on = [
    aws_cloudwatch_log_group.lambda,
  ]

  tags = var.tags
}

# ─────────────────────────────────────────────
# CloudWatch Log Groups — 90-day retention, KMS encryption
# ─────────────────────────────────────────────

resource "aws_cloudwatch_log_group" "lambda" {
  # checkov:skip=CKV_AWS_338: 90-day retention is deliberate; these logs are for debugging, the permanent record of contacts is in S3.
  name              = "/aws/lambda/${var.project_name}-viirs-orchestrator"
  retention_in_days = 90
  kms_key_id        = var.kms_key_arn

  tags = var.tags
}

resource "aws_cloudwatch_log_group" "codebuild" {
  # checkov:skip=CKV_AWS_338: 90-day retention is deliberate; these logs are for debugging, the permanent record of contacts is in S3.
  name              = "/aws/codebuild/${var.project_name}-viirs-visualization"
  retention_in_days = 90
  kms_key_id        = var.kms_key_arn

  tags = var.tags
}
