# main.tf - Polar2Grid side-by-side trial: private ECR repo, log group, Batch job definition.
#
# GPL RULE (polar2grid and satpy are GPL-3.0): the image built for this repo MUST stay
# in this PRIVATE ECR repository of this account. Never make the repository public,
# never add a repository policy or replication that shares it with another account or
# a third party (that would be "conveying" the software and trigger GPL obligations).
# Polar2Grid runs only as a separate CLI command from scripts/viirs/p2g_render.sh.
#
# COMPUTE PLACEMENT: no new compute environment and no new job queue. The job is
# submitted by the operator to the EXISTING on-demand queue "<project>-agg-queue"
# (owned by module.batch_compute). A job definition is not bound to a queue in
# Terraform, so only the definition lives here.
#
# WHY A NEW JOB DEFINITION (not the existing "<project>-render"): the container image is
# part of the job definition's containerProperties; Batch SubmitJob containerOverrides
# can change command, environment and resources but NOT the image. The existing render
# definition also carries roles that may write products/*, which this trial must never
# be able to touch.

data "aws_region" "current" {}

locals {
  log_group_name = "/aws/batch/${var.project_name}-p2g"
}

###############################################################################
# ECR repository - private, KMS encrypted, scan on push
###############################################################################

resource "aws_ecr_repository" "polar2grid" {
  # checkov:skip=CKV_AWS_51: mutable tags because the Batch job definition pulls :latest, same as the render image.
  # Trial-only private repo, scan on push, lifecycle policy keeps 3 images.
  name                 = "${var.project_name}-polar2grid"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = var.kms_key_arn
  }

  tags = merge(var.tags, {
    Name = "${var.project_name}-polar2grid"
  })
}

resource "aws_ecr_lifecycle_policy" "polar2grid" {
  repository = aws_ecr_repository.polar2grid.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Keep last 3 images"
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = 3
        }
        action = {
          type = "expire"
        }
      }
    ]
  })
}

###############################################################################
# CloudWatch Log Group - Polar2Grid Batch jobs
###############################################################################

resource "aws_cloudwatch_log_group" "p2g" {
  # checkov:skip=CKV_AWS_338: 90-day retention is deliberate for job execution logs.
  # The permanent science products live in S3 (products-p2g/); these are operational logs.
  name              = local.log_group_name
  retention_in_days = 90
  kms_key_id        = var.kms_key_arn

  tags = merge(var.tags, {
    Name = local.log_group_name
  })
}

###############################################################################
# Batch Job Definition - Polar2Grid render (on-demand EC2, 8 vCPU / 30 GiB)
###############################################################################
# Env contract = scripts/viirs/p2g_render.sh. Declared here with real defaults:
#   INPUT_BUCKET, KMS_KEY_ID, ENABLE_GEOTIFF, P2G_PRODUCTS.
# Supplied at submit time via containerOverrides.environment (Ref:: does not work
# in environment[]): INPUT_PREFIX (contacts/{CONTACT_DATE}/{CONTACT_ID}),
# CONTACT_ID, CONTACT_DATE (YYYY/MM/DD). Optional: P2G_OUTPUT_BUCKET.
# 30720 MiB needs m6i.2xlarge (c6i.2xlarge has 16 GiB), same as the render job.

resource "aws_batch_job_definition" "p2g" {
  name                  = "${var.project_name}-p2g"
  type                  = "container"
  platform_capabilities = ["EC2"]

  container_properties = jsonencode({
    image = "${aws_ecr_repository.polar2grid.repository_url}:latest"

    resourceRequirements = [
      { type = "VCPU", value = "8" },
      { type = "MEMORY", value = "30720" },
    ]

    command = ["/bin/bash", "/opt/scripts/viirs/p2g_render.sh"]

    environment = [
      { name = "INPUT_BUCKET", value = var.data_bucket_name },
      { name = "KMS_KEY_ID", value = var.kms_key_arn },
      { name = "ENABLE_GEOTIFF", value = "true" },
      { name = "P2G_PRODUCTS", value = var.default_products },
    ]

    jobRoleArn       = aws_iam_role.job.arn
    executionRoleArn = aws_iam_role.execution.arn

    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.p2g.name
        "awslogs-region"        = data.aws_region.current.id
        "awslogs-stream-prefix" = "p2g"
      }
    }
  })

  # Single attempt on on-demand capacity; a trial run is re-submitted by hand.
  retry_strategy {
    attempts = 1
  }

  # 7200 s = 2 h: full-pass night RGBs are slower than the nasa branch render.
  timeout {
    attempt_duration_seconds = 7200
  }

  tags = merge(var.tags, {
    Name = "${var.project_name}-p2g"
  })
}
