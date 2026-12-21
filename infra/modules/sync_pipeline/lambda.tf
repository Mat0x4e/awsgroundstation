# lambda.tf — Receiver Arm Trigger Lambda, IAM role, and CloudWatch Log Group
#
# Unlike modules/sdr_pipeline's Trigger Lambda (invoked post-hoc by Step
# Functions once data already sits in S3), this Lambda is invoked directly by
# an EventBridge PREPASS rule (see eventbridge.tf) BEFORE AOS: it writes the
# contact id as the instance tag SyncContactId, starts the receiver EC2 if
# stopped, waits for running state and SSM Online, then VERIFIES readiness by
# running the read-only health script and emits ReadyFailure metrics. Nothing is
# armed per contact: the DDX and the listener service start at boot, so a Lambda
# failure is an alarm, not a lost pass (design 5.5).
#
# The corresponding "finish" step (rotate the listener segment, upload evidence
# and the CADU capture to S3) is invoked directly by Step Functions via SSM SDK integration
# (see step_functions.tf and iam.tf's sfn role) rather than through a second
# Lambda, since Step Functions can call ssm:sendCommand natively.

###############################################################################
# Package the Lambda handler into a zip archive
###############################################################################

data "archive_file" "receiver_arm" {
  type        = "zip"
  source_dir  = "${path.module}/../../../lambdas/receiver_arm"
  output_path = "${path.module}/../../../.build/receiver_arm.zip"

  # Fixed mode and no bytecode keep the zip hash stable across runners.
  output_file_mode = "0644"
  excludes         = ["__pycache__", "__pycache__/*"]
}

###############################################################################
# IAM Role for the Receiver Arm Lambda
###############################################################################

resource "aws_iam_role" "receiver_arm_lambda" {
  name        = "${var.project_name}-sync-receiver-arm"
  description = "Allows the Receiver Arm Lambda to tag and start the receiver EC2 instance, run the health check over SSM and emit readiness metrics"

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
    Name    = "${var.project_name}-sync-receiver-arm"
    Service = "sync-pipeline"
  })
}

resource "aws_iam_role_policy" "receiver_arm_lambda" {
  name = "${var.project_name}-sync-receiver-arm-policy"
  role = aws_iam_role.receiver_arm_lambda.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # EC2 — start and describe the receiver instance
      {
        Sid      = "EC2StartInstance"
        Effect   = "Allow"
        Action   = ["ec2:StartInstances"]
        Resource = "arn:aws:ec2:${data.aws_region.current.id}:${var.account_id}:instance/${aws_instance.receiver.id}"
      },
      # EC2 -- write the contact id tag (works on a stopped instance). Limited to the
      # receiver instance and to the single tag key SyncContactId.
      {
        Sid      = "EC2TagContactId"
        Effect   = "Allow"
        Action   = ["ec2:CreateTags"]
        Resource = "arn:aws:ec2:${data.aws_region.current.id}:${var.account_id}:instance/${aws_instance.receiver.id}"
        Condition = {
          "ForAllValues:StringEquals" = {
            "aws:TagKeys" = ["SyncContactId"]
          }
        }
      },
      # ec2:DescribeInstances does not support resource-level scoping
      # checkov:skip=CKV_AWS_355: ec2:DescribeInstances cannot be scoped to a specific resource ARN
      {
        Sid      = "EC2DescribeInstances"
        Effect   = "Allow"
        Action   = ["ec2:DescribeInstances"]
        Resource = "*"
      },
      # SSM — send commands to the receiver instance only
      {
        Sid    = "SSMSendCommand"
        Effect = "Allow"
        Action = ["ssm:SendCommand"]
        Resource = [
          "arn:aws:ec2:${data.aws_region.current.id}:${var.account_id}:instance/${aws_instance.receiver.id}",
          "arn:aws:ssm:${data.aws_region.current.id}::document/AWS-RunShellScript",
        ]
      },
      # ssm:DescribeInstanceInformation does not support resource-level
      # scoping -- used by _wait_for_ssm_online to confirm the SSM agent has
      # registered before the health check, since EC2 "running" alone isn't sufficient.
      # checkov:skip=CKV_AWS_355: ssm:DescribeInstanceInformation cannot be scoped to a specific resource ARN
      {
        Sid      = "SSMDescribeInstanceInformation"
        Effect   = "Allow"
        Action   = ["ssm:DescribeInstanceInformation"]
        Resource = "*"
      },
      # ssm:GetCommandInvocation reads the health-script result. It is not
      # scopable below the account (the command id is only known at run time).
      # checkov:skip=CKV_AWS_355: ssm:GetCommandInvocation cannot be scoped to a specific resource ARN
      {
        Sid      = "SSMGetCommandInvocation"
        Effect   = "Allow"
        Action   = ["ssm:GetCommandInvocation"]
        Resource = "*"
      },
      # Readiness metrics (ReceiverReadyFailure, DdxReadyFailure, ListenerReadyFailure).
      # cloudwatch:PutMetricData does not support resource ARNs; the namespace
      # condition is the scope.
      # checkov:skip=CKV_AWS_355: cloudwatch:PutMetricData cannot be scoped to a resource ARN, limited by the cloudwatch:namespace condition
      {
        Sid      = "PutMetricDataReadiness"
        Effect   = "Allow"
        Action   = ["cloudwatch:PutMetricData"]
        Resource = "*"
        Condition = {
          StringEquals = {
            "cloudwatch:namespace" = "SyncPipeline"
          }
        }
      },
      # KMS -- starting an instance whose root volume is encrypted with the CMK
      # needs the caller to create a grant for EC2 (else the instance falls back
      # to stopped with Client.InvalidKMSKey). Limited to EC2 use of this key.
      # The key policy's root-account statement delegates to IAM, so no key
      # policy change is needed.
      {
        Sid    = "KMSForEncryptedRootVolume"
        Effect = "Allow"
        Action = [
          "kms:Decrypt",
          "kms:GenerateDataKeyWithoutPlaintext",
          "kms:DescribeKey",
        ]
        Resource = var.kms_key_arn
        Condition = {
          StringEquals = {
            "kms:ViaService" = "ec2.${data.aws_region.current.id}.amazonaws.com"
          }
        }
      },
      {
        Sid      = "KMSCreateGrantForAwsResources"
        Effect   = "Allow"
        Action   = ["kms:CreateGrant"]
        Resource = var.kms_key_arn
        Condition = {
          Bool = {
            "kms:GrantIsForAWSResource" = "true"
          }
          StringEquals = {
            "kms:ViaService" = "ec2.${data.aws_region.current.id}.amazonaws.com"
          }
        }
      },
      # CloudWatch Logs — write Lambda execution logs
      {
        Sid    = "CloudWatchLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "${aws_cloudwatch_log_group.receiver_arm.arn}:*"
      },
    ]
  })
}

###############################################################################
# CloudWatch Log Group — 14-day retention
###############################################################################

resource "aws_cloudwatch_log_group" "receiver_arm" {
  # checkov:skip=CKV_AWS_338: 14-day retention is deliberate; these logs are for debugging, the permanent record of contacts is in S3.
  name              = "/aws/lambda/${var.project_name}-sync-receiver-arm"
  retention_in_days = 14
  kms_key_id        = var.kms_key_arn

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-arm"
    Service = "sync-pipeline"
  })
}

###############################################################################
# Lambda Function
###############################################################################

resource "aws_lambda_function" "receiver_arm" {
  # checkov:skip=CKV_AWS_116: error alarms exist and triggers are low volume; no replay store needed.
  # checkov:skip=CKV_AWS_117: a VPC would need NAT or about 6 VPC endpoints (recurring cost, cold start); the function only calls AWS APIs.
  # checkov:skip=CKV_AWS_272: single-owner repo, deployed by Terraform from reviewed PRs; code signing not warranted.
  # checkov:skip=CKV_AWS_115: low-volume function with a single trigger; reserved concurrency would shrink the account pool and a throttle could drop a contact trigger.
  # checkov:skip=CKV_AWS_173: environment variables hold only ARNs, resource ids and tuning values, no secrets; the default Lambda encryption at rest applies.
  # checkov:skip=CKV_AWS_50: X-Ray tracing not needed; CloudWatch Logs and metrics give sufficient observability, consistent with the Step Functions skip.
  function_name = "${var.project_name}-sync-receiver-arm"
  description   = "Tags the contact id, starts the sync receiver EC2 and verifies its readiness before AOS"

  filename         = data.archive_file.receiver_arm.output_path
  source_code_hash = data.archive_file.receiver_arm.output_base64sha256

  role        = aws_iam_role.receiver_arm_lambda.arn
  runtime     = "python3.12"
  handler     = "handler.lambda_handler"
  memory_size = 256

  # 540s covers the handler's worst-case budget (design 5.5): up to 240s
  # waiting for EC2 running state, plus up to 120s waiting for the SSM agent
  # to register Online, plus the verify loop (var.receiver_verify_timeout_seconds,
  # 120s by default) and call overhead. It must stay below the pre-pass lead
  # time (contact_pre_pass_duration_seconds), checked by the precondition below.
  timeout = 540

  environment {
    variables = {
      RECEIVER_INSTANCE_ID   = aws_instance.receiver.id
      RECEIVER_WAN_PORT      = tostring(var.receiver_wan_port)
      RECEIVER_LAN_PORT      = tostring(var.receiver_lan_port)
      RECEIVER_DATAFLOW_IP   = aws_network_interface.receiver.private_ip
      VERIFY_TIMEOUT_SECONDS = tostring(var.receiver_verify_timeout_seconds)
    }
  }

  depends_on = [aws_cloudwatch_log_group.receiver_arm]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-arm"
    Service = "sync-pipeline"
  })

  lifecycle {
    precondition {
      condition     = 540 < var.contact_pre_pass_duration_seconds
      error_message = "The receiver_arm Lambda timeout (540 s) must stay below contact_pre_pass_duration_seconds, or a slow start could outlast the pre-pass window."
    }
  }
}

###############################################################################
# Resource-based permission -- allows the eventbridge.tf PREPASS rule to
# invoke this Lambda directly, without a dedicated IAM role (EventBridge ->
# Lambda targets use a Lambda resource policy, not an assumed role).
###############################################################################

resource "aws_lambda_permission" "receiver_arm_eventbridge" {
  statement_id  = "AllowEventBridgePrepass"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.receiver_arm.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.contact_prepass.arn
}
