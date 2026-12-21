# lambda.tf — Aggregation Trigger Lambda, IAM role, and CloudWatch Log Group
# Implements Requirements 3.2, 3.3, and 7.2 of the ec2-aggregation spec.
#
# The Trigger Lambda starts the aggregation EC2 instance, waits for running
# state, and issues an SSM Run Command to begin the aggregation script.
# Step Functions invokes this Lambda as the FinalAggregation state.

###############################################################################
# Package the Lambda handler into a zip archive
###############################################################################

data "archive_file" "aggregation_trigger" {
  type        = "zip"
  source_dir  = "${path.module}/../../../lambdas/aggregation_trigger"
  output_path = "${path.module}/../../../.build/aggregation_trigger.zip"

  # Fixed mode and no bytecode keep the zip hash stable across runners.
  output_file_mode = "0644"
  excludes         = ["__pycache__", "__pycache__/*"]
}

###############################################################################
# IAM Role for the Trigger Lambda (task 1.2)
###############################################################################

resource "aws_iam_role" "aggregation_trigger_lambda" {
  name        = "${var.project_name}-aggregation-trigger"
  description = "Allows the Trigger Lambda to start the aggregation EC2 instance and issue SSM commands"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "lambda.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })

  tags = merge(var.tags, {
    Name    = "${var.project_name}-aggregation-trigger"
    Service = "sdr-pipeline"
  })
}

# Least-privilege policy: EC2 start/describe + SSM send/get scoped to the instance
resource "aws_iam_role_policy" "aggregation_trigger_lambda" {
  name = "${var.project_name}-aggregation-trigger-policy"
  role = aws_iam_role.aggregation_trigger_lambda.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # EC2 — start and describe the aggregation instance
      {
        Sid      = "EC2StartInstance"
        Effect   = "Allow"
        Action   = ["ec2:StartInstances"]
        Resource = "arn:aws:ec2:${data.aws_region.current.id}:${var.account_id}:instance/${aws_instance.aggregation.id}"
      },
      # ec2:DescribeInstances does not support resource-level scoping
      # checkov:skip=CKV_AWS_355: ec2:DescribeInstances cannot be scoped to a specific resource ARN
      {
        Sid      = "EC2DescribeInstances"
        Effect   = "Allow"
        Action   = ["ec2:DescribeInstances"]
        Resource = "*"
      },
      # SSM — send commands to the aggregation instance only
      {
        Sid    = "SSMSendCommand"
        Effect = "Allow"
        Action = ["ssm:SendCommand"]
        Resource = [
          "arn:aws:ec2:${data.aws_region.current.id}:${var.account_id}:instance/${aws_instance.aggregation.id}",
          "arn:aws:ssm:${data.aws_region.current.id}::document/AWS-RunShellScript",
        ]
      },
      # SSM — poll command status; GetCommandInvocation does not support resource-level scoping
      # checkov:skip=CKV_AWS_355: ssm:GetCommandInvocation cannot be scoped to a specific resource ARN
      {
        Sid      = "SSMGetCommandInvocation"
        Effect   = "Allow"
        Action   = ["ssm:GetCommandInvocation"]
        Resource = "*"
      },
      # CloudWatch Logs — write Lambda execution logs
      {
        Sid    = "CloudWatchLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "${aws_cloudwatch_log_group.aggregation_trigger.arn}:*"
      },
    ]
  })
}

###############################################################################
# CloudWatch Log Group — 14-day retention
###############################################################################

resource "aws_cloudwatch_log_group" "aggregation_trigger" {
  # checkov:skip=CKV_AWS_338: 14-day retention is deliberate; these logs are for debugging, the permanent record of contacts is in S3.
  name              = "/aws/lambda/${var.project_name}-aggregation-trigger"
  retention_in_days = 14
  kms_key_id        = var.kms_key_arn

  tags = merge(var.tags, {
    Name    = "${var.project_name}-aggregation-trigger"
    Service = "sdr-pipeline"
  })
}

###############################################################################
# Lambda Function
###############################################################################

resource "aws_lambda_function" "aggregation_trigger" {
  # checkov:skip=CKV_AWS_116: error alarms exist and triggers are low volume; no replay store needed.
  # checkov:skip=CKV_AWS_117: a VPC would need NAT or about 6 VPC endpoints (recurring cost, cold start); the function only calls AWS APIs.
  # checkov:skip=CKV_AWS_272: single-owner repo, deployed by Terraform from reviewed PRs; code signing not warranted.
  # checkov:skip=CKV_AWS_115: low-volume function with a single trigger; reserved concurrency would shrink the account pool and a throttle could drop a contact trigger.
  # checkov:skip=CKV_AWS_173: environment variables hold only ARNs, resource ids and tuning values, no secrets; the default Lambda encryption at rest applies.
  # checkov:skip=CKV_AWS_50: X-Ray tracing not needed; CloudWatch Logs and metrics give sufficient observability, consistent with the Step Functions skip.
  function_name = "${var.project_name}-aggregation-trigger"
  description   = "Starts EC2 aggregation instance and issues SSM Run Command for NOAA-20 SDR pipeline"

  filename         = data.archive_file.aggregation_trigger.output_path
  source_code_hash = data.archive_file.aggregation_trigger.output_base64sha256

  role        = aws_iam_role.aggregation_trigger_lambda.arn
  runtime     = "python3.12"
  handler     = "handler.lambda_handler"
  memory_size = 256

  # 300s so the handler's 240s instance-start poll can actually run to completion.
  # A 60s budget discarded a full run on 2026-08-31 when EC2 returned
  # Server.InternalError and the instance needed a second start attempt.
  timeout = 300

  environment {
    variables = {
      AGGREGATION_INSTANCE_ID = aws_instance.aggregation.id
    }
  }

  # Ensure log group exists before Lambda creates its first log stream
  depends_on = [aws_cloudwatch_log_group.aggregation_trigger]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-aggregation-trigger"
    Service = "sdr-pipeline"
  })
}
