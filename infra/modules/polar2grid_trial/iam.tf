# iam.tf - least-privilege IAM for the Polar2Grid trial.
#
# Roles:
#   1. job        - task role of the running container (S3 read contacts/*, write products-p2g/*)
#   2. execution  - ECS task execution role (ECR pull of the p2g repo + log stream write)
#   3. codebuild  - service role of the image build project
#
# Dedicated roles (not the batch_compute ones): the render job role can write products/*,
# which this trial must never be able to do, and the shared execution roles are scoped to
# other ECR repositories and log groups.

###############################################################################
# 1. Job role (container task role)
###############################################################################

resource "aws_iam_role" "job" {
  name        = "${var.project_name}-p2g-job"
  description = "Task role for Polar2Grid trial Batch jobs - S3 read contacts/*, write products-p2g/* only, KMS, logs, namespace-conditioned metrics"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "ecs-tasks.amazonaws.com" }
        Action    = "sts:AssumeRole"
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = var.account_id
          }
        }
      }
    ]
  })

  tags = merge(var.tags, {
    Name = "${var.project_name}-p2g-job"
  })
}

resource "aws_iam_role_policy" "job" {
  name = "${var.project_name}-p2g-job-policy"
  role = aws_iam_role.job.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      # Read the SDR/GEO inputs (aws s3 sync from contacts/{date}/{id}/sdr/), as the nasa branch does.
      {
        Sid      = "S3ReadContactsPrefix"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${var.data_bucket_arn}/contacts/*"
      },
      # Write products under products-p2g/ ONLY. Never products/ (the production render output).
      # GetObject is needed by aws s3 sync to compare existing destination objects.
      # No DeleteObject: the script never deletes remote objects.
      {
        Sid    = "S3WriteProductsP2gPrefix"
        Effect = "Allow"
        Action = [
          "s3:PutObject",
          "s3:GetObject",
        ]
        Resource = "${var.data_bucket_arn}/products-p2g/*"
      },
      # ListBucket is a bucket-level action; conditioned to the two prefixes the job touches.
      {
        Sid      = "S3ListPermittedPrefixes"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = var.data_bucket_arn
        Condition = {
          StringLike = {
            "s3:prefix" = [
              "contacts/*",
              "products-p2g/*",
            ]
          }
        }
      },
      {
        Sid    = "KMSAccess"
        Effect = "Allow"
        Action = [
          "kms:Encrypt",
          "kms:Decrypt",
          "kms:GenerateDataKey",
        ]
        Resource = var.kms_key_arn
      },
      {
        Sid    = "CloudWatchLogsWrite"
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "${aws_cloudwatch_log_group.p2g.arn}:*"
      },
      # p2g_render.sh emits ProductsWritten and VisualizationFailed in SDRPipeline.
      # Resource "*" is required: PutMetricData has no resource-level scope.
      {
        Sid      = "CloudWatchPutMetricDataScopedNamespace"
        Effect   = "Allow"
        Action   = ["cloudwatch:PutMetricData"]
        Resource = "*"
        Condition = {
          StringEquals = {
            "cloudwatch:namespace" = "SDRPipeline"
          }
        }
      },
    ]
  })
}

###############################################################################
# 2. Execution role (ECS task execution role)
###############################################################################

resource "aws_iam_role" "execution" {
  name        = "${var.project_name}-p2g-execution"
  description = "ECS task execution role for Polar2Grid trial Batch jobs - ECR pull on the p2g repo and log stream write only"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "ecs-tasks.amazonaws.com" }
        Action    = "sts:AssumeRole"
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = var.account_id
          }
        }
      }
    ]
  })

  tags = merge(var.tags, {
    Name = "${var.project_name}-p2g-execution"
  })
}

resource "aws_iam_role_policy" "execution" {
  name = "${var.project_name}-p2g-execution-policy"
  role = aws_iam_role.execution.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "ECRPullImage"
        Effect = "Allow"
        Action = [
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchGetImage",
          "ecr:BatchCheckLayerAvailability",
        ]
        Resource = aws_ecr_repository.polar2grid.arn
      },
      # GetAuthorizationToken cannot be scoped to a repository (registry-level action).
      {
        Sid      = "ECRAuthTokenUnScopeable"
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Sid    = "CloudWatchLogsWrite"
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "${aws_cloudwatch_log_group.p2g.arn}:*"
      },
    ]
  })
}

###############################################################################
# 3. CodeBuild service role (image build)
###############################################################################

resource "aws_iam_role" "codebuild" {
  name        = "${var.project_name}-p2g-codebuild-service"
  description = "Service role of the Polar2Grid image build project - push to the p2g ECR repo and write build logs only"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "codebuild.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })

  tags = merge(var.tags, {
    Name = "${var.project_name}-p2g-codebuild-service"
  })
}

resource "aws_iam_role_policy" "codebuild" {
  name = "${var.project_name}-p2g-codebuild-policy"
  role = aws_iam_role.codebuild.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "CloudWatchLogs"
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents",
        ]
        Resource = "arn:aws:logs:${data.aws_region.current.id}:${var.account_id}:log-group:/aws/codebuild/${var.project_name}-p2g-docker-build:*"
      },
      {
        Sid      = "ECRAuthTokenUnScopeable"
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Sid    = "ECRPushPullImage"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:InitiateLayerUpload",
          "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload",
          "ecr:PutImage",
          "ecr:BatchGetImage",
          "ecr:GetDownloadUrlForLayer",
        ]
        Resource = aws_ecr_repository.polar2grid.arn
      },
      # The ECR repository and the build logs are encrypted with the project CMK.
      {
        Sid    = "KMSEncryptDecrypt"
        Effect = "Allow"
        Action = [
          "kms:Encrypt",
          "kms:Decrypt",
          "kms:GenerateDataKey",
        ]
        Resource = var.kms_key_arn
      },
    ]
  })
}
